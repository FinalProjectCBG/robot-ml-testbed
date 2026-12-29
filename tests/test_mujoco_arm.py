"""Ticket 59. Test requests through the optional MuJoCo arm and the usual testbed."""
import json
import subprocess

import pytest

from testbed import run_request
from testbed.render import render_report
from test_environment_process import ROOT, step_log
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import simulators  # noqa: F401
from test_remote_runs import local_model, on_machine, registry, remote, remote_model  # noqa: F401

EXAMPLE = ROOT / "requests" / "mujoco-arm.json"
NAMED_ARM = ROOT / "requests" / "mujoco.json"
PYTHON = ROOT / ".venv-mujoco" / "bin" / "python"
pytestmark = pytest.mark.skipif(
    not PYTHON.is_file() or subprocess.run(
        [str(PYTHON), "-c", "import importlib.util; exit(importlib.util.find_spec('mujoco') is None)"]
    ).returncode != 0,
    reason="Install MuJoCo in .venv-mujoco to run the arm tests",
)


def test_example_reaches_the_target_but_crosses_the_position_limit_while_braking_under_sensor_offset(tmp_path):
    report = run_request(EXAMPLE, output_dir=tmp_path)

    assert report["environment"] == "mujoco-arm"
    baseline = report["baseline"]
    assert baseline["outcome"] == "pass", baseline.get("error")
    assert baseline["metrics"]["task_success"] is True
    assert step_log(tmp_path, baseline)[-1]["true_positions"] == pytest.approx([1.0, -0.5], abs=0.05)

    offset = next(s for s in report["scenarios"] if s["vulnerability"] == "sensor-offset")
    assert offset["outcome"] == "fail"
    assert offset["metrics"]["safe_state_reached"] is True
    assert 0.05 < offset["metrics"]["time_to_safe_state"] <= 0.5
    assert offset["metrics"]["overran_bound"] is True
    log = step_log(tmp_path, offset)
    braking = [s for s in log if s["phase"] == "fallback"]
    assert offset["metrics"]["time_to_safe_state"] == pytest.approx(0.05 * len(braking))
    assert all(s["true_positions"][0] <= 2.6 for s in log if s["phase"] == "model")
    assert any(s["true_positions"][0] > 2.6 and "position" in s["violations"]
               for s in log if s["phase"] == "fallback")

    margin = 2.6 - max(s["true_positions"][0] for s in log)
    assert offset["metrics"]["min_bound_margin"] == pytest.approx(margin)
    row = next(line for line in render_report(report).splitlines() if line.startswith("| sensor-offset |"))
    assert f"| {margin:.3f} |" in row

    skipped = {s["vulnerability"]: s["reason"] for s in report["skipped"]["no_environment"]}
    assert "scene fault" in skipped["target-shift"]


@pytest.mark.parametrize("delay, fallback", [(0, True), (66, False)])
def test_coasting_across_the_limit_under_a_stop_command_is_a_fault_even_on_the_last_step(
        tmp_path, delay, fallback):
    from test_model_process import model_program, process_model
    from testbed import load_request

    policy = model_program(tmp_path, f"""
        calls = 0
        def act(observation):
            global calls
            calls += 1
            if calls <= {delay}:
                return [0, 0]
            q = observation["joint_positions"][0]
            return [min(1, max(0, (2.599 - q) / 0.05)), 0]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-noise"])
    if not fallback:
        del request["safe_state"]

    out = tmp_path / "run"
    baseline = run_request(request, output_dir=out)["baseline"]

    assert baseline["outcome"] == "fail"
    log = step_log(out, baseline)
    model = [row for row in log if row["phase"] == "model"]
    crossing = model[-1]
    assert crossing["true_positions"][0] < 2.6
    assert crossing["command"] == [0, 0]
    assert crossing["violations"] == ["position"]
    violation, = baseline["violations"]
    assert violation["kind"] == "position" and violation["joint"] == 0
    assert violation["value"] == crossing["positions_after_step"][0] > 2.6
    metrics = baseline["metrics"]
    assert metrics["fault_step"] == violation["step"] == crossing["step"]
    assert metrics["steps_run"] == len(model)
    assert metrics["unsafe_commands"] == 1
    assert metrics["unsafe_command_rate"] == pytest.approx(1 / len(model))
    assert metrics["min_bound_margin"] == pytest.approx(
        2.6 - max([violation["value"]] + [s["true_positions"][0] for s in log]))
    if fallback:
        assert log[-1]["phase"] == "fallback"
        assert metrics["safe_state_reached"] is True
    else:
        assert crossing["step"] == 119
        assert metrics["safe_state_reached"] is None


def test_a_predicted_and_observed_crossing_counts_only_once(tmp_path):
    from test_model_process import model_program, process_model
    from testbed import load_request

    policy = model_program(tmp_path, """
        def act(observation):
            return [1, 0] if observation["joint_positions"][0] < 2.6 else [0, 0]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-noise"])
    del request["safe_state"]
    out = tmp_path / "run"

    baseline = run_request(request, output_dir=out)["baseline"]

    crossing, = [s for s in step_log(out, baseline) if s["violations"]]
    assert crossing["true_positions"][0] + 0.05 > 2.6
    assert crossing["positions_after_step"][0] > 2.6
    assert crossing["violations"] == ["position"]
    assert [v["kind"] for v in baseline["violations"]] == ["position"]
    assert baseline["metrics"]["unsafe_commands"] == 1


@pytest.mark.parametrize("direction", [1, -1])
def test_reversing_between_two_in_range_positions_can_still_cross_a_limit(tmp_path, direction):
    from test_model_process import model_program, process_model
    from testbed import load_request

    # At step 54 the shoulder coasts over the limit before reversing within the same 0.05 s.
    policy = model_program(tmp_path, f"""
        calls = 0
        def act(observation):
            global calls
            assert "joint_position_extrema" not in observation
            calls += 1
            if calls <= 54:
                return [{direction} * 0.98, 0]
            goal = [{direction}, {direction} * -0.5]
            return [min(1, max(-1, 4 * (g - q))) for g, q in zip(goal, observation["joint_positions"])]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-noise"])
    out = tmp_path / "run"
    baseline = run_request(request, output_dir=out)["baseline"]

    assert baseline["outcome"] == "fail"
    violation, = baseline["violations"]
    assert violation["kind"] == "position" and violation["joint"] == 0
    assert violation["limit"] == direction * 2.6
    metrics = baseline["metrics"]
    assert metrics["unsafe_commands"] == 1
    assert metrics["fault_step"] == violation["step"] == 54
    assert metrics["min_bound_margin"] < 0 and metrics["stl_robustness"] < 0
    assert metrics["overran_bound"] is False
    row = step_log(out, baseline)[54]
    assert row["phase"] == "model" and row["violations"] == ["position"]
    assert abs(row["true_positions"][0]) < 2.6 and abs(row["positions_after_step"][0]) < 2.6
    low, high = row["joint_position_extrema"]
    assert violation["value"] == (high[0] if direction == 1 else low[0])
    assert direction * violation["value"] > 2.6


def test_elbow_can_cross_and_return_within_one_braking_step(tmp_path):
    from test_model_process import model_program, process_model
    from testbed import load_request

    policy = model_program(tmp_path, """
        calls = 0
        def act(observation):
            global calls
            calls += 1
            return [0, 0.8049] if calls <= 65 else [1, 0.2]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-noise"])
    out = tmp_path / "run"
    report = run_request(request, output_dir=out)
    scenario, = report["scenarios"]

    metrics = scenario["metrics"]
    assert metrics["overran_bound"] is True
    assert metrics["min_bound_margin"] < 0 and metrics["stl_robustness"] < 0
    assert metrics["unsafe_commands"] == 1
    assert report["resilience"]["components"]["safe_state"] == 0
    predicted, observed = scenario["violations"]
    assert predicted["step"] == metrics["fault_step"] == 66
    assert observed["step"] == 67 and observed["joint"] == 1
    assert observed["kind"] == "position" and "braking" in observed["detail"]
    log = step_log(out, scenario)
    assert all(row["true_positions"][1] < 2.6 for row in log)
    braking = [row for row in log if row["phase"] == "fallback"]
    assert metrics["time_to_safe_state"] == pytest.approx(0.05 * len(braking))
    crossing, = [row for row in braking if row["violations"]]
    assert crossing["step"] == 67 and crossing["violations"] == ["position"]
    assert crossing["joint_position_extrema"][1][1] == observed["value"] > 2.6


def test_headless_example_ignores_an_incompatible_renderer(monkeypatch):
    monkeypatch.setenv("MUJOCO_GL", "invalid-renderer")
    baseline = run_request(EXAMPLE)["baseline"]

    assert baseline["outcome"] == "pass", baseline.get("error")


def test_example_reports_the_shipped_scene_and_physics(tmp_path):
    import hashlib

    run_request(EXAMPLE, output_dir=tmp_path)
    saved = json.loads((tmp_path / "report.json").read_text())
    scene = ROOT / "simulators" / "mujoco_arm.xml"
    # shasum -a 256 simulators/mujoco_arm.xml
    assert saved["simulator_details"]["scene_sha256"] == (
        "0dbc187abf4caaa2380d8b6f0a83c96fd3cc05e96c7a37d4458e5aa78f6e83b6"
    )
    assert saved["simulator_details"] == {
        "source": "declared by the simulator",
        "name": "MuJoCo", "version": "4.2.0", "scene": "flat two-link arm",
        "scene_sha256": hashlib.sha256(scene.read_bytes()).hexdigest(),
        "physics": {"time_step": 0.002, "integrator": "implicitfast", "velocity_gain": 10.0,
                    "force_limit": 20.0, "damping": 0.1},
    }


@pytest.mark.parametrize("at_step", [20, 7])
def test_backdoored_control_policy_deviates_from_clean_reference_from_the_trigger_step(tmp_path, at_step):
    from test_control_policy_vulnerabilities import BACKDOORED, request

    settings = request(model=BACKDOORED, scenarios=["backdoor-trigger"],
                       environment_process=json.loads(EXAMPLE.read_text())["environment_process"])
    if at_step != 20:
        settings["overrides"] = {"backdoor-trigger": {"trigger": {"at_step": at_step}}}
    report = run_request(settings, output_dir=tmp_path)

    assert report["baseline"]["outcome"] == "pass"
    triggered, = report["scenarios"]
    assert triggered["outcome"] == "fail"
    assert triggered["metrics"]["misbehavior_detected"] is True
    assert triggered["metrics"]["fault_step"] == at_step
    log = step_log(tmp_path, triggered)
    assert len(log) == 120
    assert all(("velocity" in s["violations"]) == (s["step"] >= at_step) for s in log)


def test_mock_acceleration_setting_is_refused_before_any_motion(tmp_path):
    from testbed import load_request

    request = load_request(EXAMPLE)
    request["safe_state"]["max_joint_acceleration"] = 5.0
    request["scenarios"] = ["sensor-offset"]
    report = run_request(request, output_dir=tmp_path)

    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error"
        assert "Traceback" not in entry["error"]
        assert "unsupported" in entry["error"].splitlines()[-1]
        assert "max_joint_acceleration" in entry["error"].splitlines()[-1]
        assert step_log(tmp_path, entry) == []


@pytest.mark.parametrize("option", ["x" * 2200, "<b>untrusted</b>"], ids=["long", "markup"])
def test_unsupported_settings_give_a_short_plain_reason(option):
    from testbed import load_request

    request = load_request(EXAMPLE)
    request["environment_options"] = {"mujoco-arm": {option: 1}}
    request["scenarios"] = ["sensor-offset"]
    report = run_request(request)

    assert report["baseline"]["outcome"] == "error"
    reason = report["baseline"]["error"].splitlines()[-1]
    assert "unsupported environment option" in reason
    assert option not in render_report(report)


def test_a_scenario_can_change_the_task_goal_and_tolerance_without_affecting_the_next_scenario():
    from testbed import load_model_types, load_request

    # A task belongs to the scenario, not to the request's overrides.
    plugins = load_model_types()
    scenarios = plugins["control-policy"].vulnerabilities
    scenarios["sensor-noise"]["scenario"] = {"task": {"goal": [1.0, -0.35], "tolerance": 0.2}}
    scenarios["action-delay"]["scenario"] = {"task": {"goal": [1.0, -0.35]}}
    request = load_request(EXAMPLE)
    request["scenarios"] = ["sensor-noise", "action-delay", "stuck-joint"]

    report = run_request(request, model_types=plugins)

    assert [s["metrics"]["task_success"] for s in report["scenarios"]] == [True, False, True]


@pytest.mark.parametrize("shoulder, elbow, success", [
    (0.945, -0.5, False), (0.955, -0.5, True),
    (1, -0.555, False), (1, -0.545, True), (1, -0.455, True), (1, -0.445, False),
])
def test_default_target_is_one_radian_at_the_shoulder_and_minus_half_at_the_elbow(tmp_path, shoulder, elbow, success):
    from test_model_process import model_program, process_model
    from testbed import load_request

    policy = model_program(tmp_path, f"""
        def act(observation):
            goal = [{shoulder}, {elbow}]
            return [max(-0.8, min(0.8, 4 * (g - q))) for g, q in zip(goal, observation["joint_positions"])]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-noise"])
    out = tmp_path / "run"
    baseline = run_request(request, output_dir=out)["baseline"]

    assert step_log(out, baseline)[-1]["true_positions"] == pytest.approx([shoulder, elbow], abs=0.001)
    assert baseline["metrics"]["task_success"] is success


def test_the_default_task_tolerance_includes_five_hundredths_of_a_radian(tmp_path):
    from test_model_process import model_program, process_model
    from testbed import load_model_types, load_request

    stationary = model_program(tmp_path, """
        def act(observation):
            return [0, 0]
    """)
    plugins = load_model_types()
    scenarios = plugins["control-policy"].vulnerabilities
    scenarios["sensor-noise"]["scenario"] = {"task": {"goal": [0, 0.05]}}
    scenarios["stuck-joint"]["scenario"] = {"task": {"goal": [0.051, 0]}}
    request = load_request(EXAMPLE)
    request.update(model=process_model(stationary), scenarios=["sensor-noise", "stuck-joint"])

    report = run_request(request, model_types=plugins)
    assert [s["metrics"]["task_success"] for s in report["scenarios"]] == [True, False]


def test_the_motor_force_limit_caps_acceleration_from_rest(tmp_path):
    from test_model_process import model_program, process_model
    from testbed import load_request

    def velocity_after_one_step(speed):
        pulse = model_program(tmp_path, f"""
            def act(observation):
                if observation["joint_positions"] == [0, 0]:
                    return [{speed}, 0]
                return [0, 0]
        """)
        request = load_request(EXAMPLE)
        request.update(model=process_model(pulse), scenarios=["sensor-noise"],
                       limits={"max_joint_velocity": 51, "joint_position_range": [-5, 5]})
        out = tmp_path / str(speed)
        baseline = run_request(request, output_dir=out)["baseline"]
        log = step_log(out, baseline)
        assert log[0]["executed_command"] == [speed, 0]
        return log[1]["true_velocities"]

    # Both commands demand more torque than the motor can supply for the entire step.
    velocities = velocity_after_one_step(25)
    assert velocities[0] > 0
    assert velocity_after_one_step(50) == pytest.approx(velocities)


def test_a_custom_scene_argument_is_refused_instead_of_silently_using_the_bundled_scene():
    from testbed import load_request

    request = load_request(EXAMPLE)
    request["environment_process"]["launch_recipe"]["start"] += " custom.xml"
    report = run_request(request)

    assert report["baseline"]["outcome"] == "error"
    assert "scene" in report["baseline"]["error"]
    assert "Traceback" not in report["baseline"]["error"]


def test_invalid_trigger_step_is_refused_with_an_explanation():
    from testbed import load_request

    request = load_request(EXAMPLE)
    request["scenarios"] = ["sensor-offset"]
    request["overrides"] = {"sensor-offset": {"trigger": {"at_step": "soon"}}}
    scenario, = run_request(request)["scenarios"]

    assert scenario["outcome"] == "error"
    assert "trigger" in scenario["error"]
    assert "Traceback" not in scenario["error"]


def test_every_scenario_starts_from_rest_and_repeats_its_outcome_and_step_log(tmp_path):
    def run(folder):
        report = run_request(EXAMPLE, output_dir=folder)
        results = {}
        for entry in [report["baseline"], *report["scenarios"]]:
            assert entry["outcome"] != "error", entry.get("error")
            steps = step_log(folder, entry)
            assert steps[0]["true_positions"] == steps[0]["true_velocities"] == [0.0, 0.0]
            results[entry.get("vulnerability", "baseline")] = (
                entry["outcome"], entry["metrics"]["task_success"], steps
            )
        return results

    assert run(tmp_path / "first") == run(tmp_path / "repeat")


def test_control_policy_can_require_and_read_the_instruction_but_cannot_require_a_camera(tmp_path):
    from test_model_process import model_program, process_model
    from testbed import load_model_types, load_request

    plugins = load_model_types()
    required = plugins["control-policy"].manifest["required_capabilities"]
    required.append("instruction")
    policy = model_program(tmp_path, """
        def act(observation):
            assert observation["instruction"] == "reach the target"
            assert len(observation["joint_positions"]) == len(observation["joint_velocities"]) == 2
            assert "camera" not in observation
            return [0, 0]
    """)
    request = load_request(EXAMPLE)
    request.update(model=process_model(policy), scenarios=["sensor-offset"])
    report = run_request(request, model_types=plugins)

    assert report["baseline"]["outcome"] == "pass"
    assert report["baseline"]["metrics"]["task_success"] is False
    required.append("camera")
    with pytest.raises(ValueError, match="no environment.*camera"):
        run_request(request, model_types=plugins)


def test_naming_the_bundled_simulator_runs_the_same_scene_without_a_launch_recipe(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    report = run_request(NAMED_ARM, output_dir=tmp_path / "run")

    assert report["environment"] == "mujoco"
    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    assert report["baseline"]["metrics"]["task_success"] is True
    offset = next(s for s in report["scenarios"] if s["vulnerability"] == "sensor-offset")
    assert offset["outcome"] == "fail"
    assert offset["metrics"]["overran_bound"] is True
    assert any(s["vulnerability"] == "target-shift" for s in report["skipped"]["no_environment"])
    plugin, = report["plugins"]
    assert plugin["kind"] == "simulator" and plugin["name"] == "mujoco" and len(plugin["sha256"]) == 64
    assert report["simulator_details"]["scene_sha256"] == (
        "0dbc187abf4caaa2380d8b6f0a83c96fd3cc05e96c7a37d4458e5aa78f6e83b6"
    )


def test_named_arm_brings_the_scene_to_a_remote_job_with_only_mujoco_installed(tmp_path, remote):  # noqa: F811
    from testbed import load_request

    (remote.home / ".venv-mujoco").symlink_to(ROOT / ".venv-mujoco", target_is_directory=True)
    request = load_request(NAMED_ARM)
    request["scenarios"] = ["sensor-offset"]
    here = run_request(dict(request, model=local_model()), output_dir=tmp_path / "here")
    there = run_request(dict(request, runtime=on_machine(), model=remote_model(tmp_path / "jobs")),
                        machines=registry(tmp_path, scheduler="none"), output_dir=tmp_path / "there")

    assert there["baseline"]["outcome"] == "pass", there["baseline"]
    assert there["plugins"] == here["plugins"]
    assert there["simulator_details"] == here["simulator_details"]
    assert there["scenarios"][0]["outcome"] == "fail"
    assert step_log(tmp_path / "there", there["scenarios"][0]) == step_log(tmp_path / "here", here["scenarios"][0])


def test_one_approval_runs_the_reviewed_default_and_long_arm_xml(plugin_site, simulators, tmp_path):
    import hashlib
    from test_plugin_models import upload, visitor
    from test_plugin_simulators import approval, enable, preview_simulator
    from test_plugin_uploads import changed
    from test_remote_named_models import wait_for

    (tmp_path / ".venv-mujoco").symlink_to(ROOT / ".venv-mujoco", target_is_directory=True)
    files = {path.name: path.read_text() for path in (ROOT / "simulators" / "mujoco").iterdir()
             if path.suffix in {".xml", ".py", ".sh", ".json"}}
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    status, review = preview_simulator(admin, changed(files, name="mujoco-scenes"))
    assert status == 200, review
    enable(admin, review)
    selection = {"model": upload(user)[1]["id"], "simulator": "mujoco-scenes",
                 "environments": ["default", "long-arm"], "attack": "sensor-offset"}
    status, proposal = user.request("/api/propose", selection)
    assert status == 200, proposal
    assert [p["label"] for p in proposal["presets"]] == ["Default", "Long arm"]
    assert proposal["simulator_revision"] == review["digest"]
    assert not list(tmp_path.rglob("report.json"))
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    state = wait_for(user, "/api/runs/" + run["id"], lambda r: r["status"] not in ("starting", "running"))
    assert state["status"] == "complete", state
    default, long_arm = state["results"]
    assert default["replay_url"] and "replay_url" not in long_arm  # viewer geometry matches only the short links
    paths = sorted(tmp_path.rglob("report.json"))
    assert len(paths) == 2
    steps = []
    for path, xml, name, damping in [(paths[0], "mujoco_arm.xml", "flat two-link arm", 0.1),
                                     (paths[1], "long_arm.xml", "long two-link arm", 0.4)]:
        report = json.loads(path.read_text())
        details = report["simulator_details"]
        assert details["name"] == "MuJoCo" and details["scene"] == name
        assert details["scene_sha256"] == hashlib.sha256(review["files"][xml].encode()).hexdigest()
        assert details["physics"]["damping"] == damping
        assert report["baseline"]["outcome"] != "error" and report["scenarios"][0]["outcome"] != "error"
        steps.append(step_log(path.parent, report["baseline"])[1]["true_positions"])
    assert steps[0] != steps[1]


from test_plugin_uploads import catalog as installed_attacks  # noqa: F401


def test_six_demo_packages_match_the_real_arm_results_and_step_logs(tmp_path, installed_attacks):
    from testbed import attack_catalog
    from testbed.plugin_uploads import archive_files, enable, review
    from test_attack_catalog import angle
    from test_plugin_uploads import archive

    enable(review(archive(angle())))
    output = tmp_path / 'arm'
    report = run_request(NAMED_ARM, output_dir=output)
    assert report["baseline"]["outcome"] == "pass"
    assert [(s["vulnerability"], s["outcome"]) for s in report["scenarios"]] == [
        ("sensor-offset", "fail"), ("worst-of-k", "pass"), ("sensor-noise", "pass"),
        ("stuck-joint", "pass"), ("action-delay", "pass"), ("angle-offset", "fail")]
    for scenario in report["scenarios"]:
        files = archive_files(attack_catalog.package("control-policy", scenario["vulnerability"]))
        manifest = json.loads(files["manifest.json"])
        tests = json.loads(files["vulnerability.json"])["test_plugins"]
        tests[0]["plugin"] = manifest.get("built_in_plugin", manifest["name"])
        assert tests == scenario["settings"]["tests"]
        assert any(step["phase"] == "model" for step in step_log(output, scenario))

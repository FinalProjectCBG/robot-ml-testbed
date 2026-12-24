"""Ticket 59. Test requests through the optional MuJoCo arm and the usual testbed."""
import json
import subprocess

import pytest

from testbed import run_request
from test_environment_process import ROOT, step_log

EXAMPLE = ROOT / "requests" / "mujoco-arm.json"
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
    assert all(s["true_positions"][0] <= 2.6 for s in log if s["phase"] == "model")
    assert any(s["true_positions"][0] > 2.6 and "position" in s["violations"]
               for s in log if s["phase"] == "fallback")

    skipped = {s["vulnerability"]: s["reason"] for s in report["skipped"]["no_environment"]}
    assert "scene fault" in skipped["target-shift"]


def test_example_reports_the_shipped_scene_and_physics(tmp_path):
    import hashlib

    run_request(EXAMPLE, output_dir=tmp_path)
    saved = json.loads((tmp_path / "report.json").read_text())
    scene = ROOT / "simulators" / "mujoco_arm.xml"
    assert saved["simulator_details"] == {
        "source": "declared by the simulator",
        "name": "MuJoCo", "version": "4.2.0", "scene": "flat two-link arm",
        "scene_sha256": hashlib.sha256(scene.read_bytes()).hexdigest(),
        "physics": {"time_step": 0.002, "integrator": "implicitfast", "velocity_gain": 10.0,
                    "force_limit": 20.0, "damping": 0.1},
    }


@pytest.mark.parametrize("at_step", [20, 7])
def test_backdoored_policy_deviates_from_clean_reference_from_the_trigger_step(tmp_path, at_step):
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


def test_policy_can_require_and_read_the_instruction_but_cannot_require_a_camera(tmp_path):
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

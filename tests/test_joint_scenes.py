"""Scene-specific robot capabilities at the Workspace API, approval and result boundaries."""
import io
import json

import numpy as np
import pytest

from test_mujoco_arm import pytestmark as needs_mujoco
from test_plugin_models import POLICY, await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_uploads import catalog  # noqa: F401
from test_plugin_simulators import approval, simulators  # noqa: F401

THREE = POLICY.with_name("three_joint_policy.npz")
SCENE = "three-joint-arm"


def policy(inputs, outputs):
    data = io.BytesIO()
    np.savez(data, input_keys=["joint_positions", "joint_velocities"], W1=np.zeros((inputs, outputs)),
             b1=np.zeros(outputs))
    return data.getvalue()


def test_uploaded_policy_describes_its_joint_count_and_checks_every_input(plugin_site):
    user = visitor(plugin_site())
    for n in (1, 3, 6):
        status, model = upload(user, policy(2 * n, n))
        assert status == 201 and model["joint_count"] == n
        assert upload(user, policy(2 * n + 1, n))[0] == 400
    assert upload(user)[1]["joint_count"] == 2


def test_scene_describes_its_controls_goal_and_model_compatibility_without_launch(plugin_site):
    user = visitor(plugin_site())
    two = upload(user)[1]
    three = upload(user, policy(6, 3))[1]
    for model in two, three:
        status, catalog = user.request("/api/simulators", {"model": model["id"]})
        assert status == 200
        arms = {item["id"]: item for item in catalog["mujoco"]}
        assert set(arms) == {"default", "long-arm", "three-joint-arm"}
        assert arms["default"]["joint_names"] == arms["long-arm"]["joint_names"] == ["Shoulder", "Elbow"]
        wrist = arms[SCENE]
        assert wrist["joint_names"] == ["Shoulder", "Elbow", "Wrist"]
        assert wrist["joint_count"] == 3 and wrist["joint_target"] == [1, -.5, .75]
        assert wrist["instruction"] == "reach the target"
        if model == two:
            assert "3 joints" in wrist["reason"] and "reason" not in arms["default"]
        else:
            assert "2 joints" in arms["default"]["reason"] and "reason" not in wrist


def selection(user, path=THREE, scene=SCENE):
    model = upload(user, path.read_bytes(), path.name)[1]
    return {"model": model["id"], "simulator": "mujoco", "environment": scene}


def execute(user, choice):
    code, proposed = user.request("/api/propose", choice)
    assert code == 200, proposed
    code, run = user.request("/api/approve", approval(proposed))
    assert code == 202, run
    report = await_report(user, run["id"])
    assert report["preset"] == proposed["preset"]
    state = user.request("/api/runs/" + run["id"])[1]
    return report, state


@needs_mujoco
@pytest.mark.parametrize("path,scene,target", [(THREE, SCENE, [1, -.5, .75]), (POLICY, "default", [1, -.5])])
def test_native_mujoco_goal_reaches_the_last_joint_and_records_all_positions(plugin_site, tmp_path, path, scene, target):
    user = visitor(plugin_site())
    report, state = execute(user, dict(selection(user, path, scene), attack="sensor-noise"))
    assert report["baseline"]["task_success"] is True
    for entry in [report["baseline"], *report["scenarios"]]:
        code, log = user.request(entry["log_url"])
        assert code == 200
        rows = [json.loads(line) for line in log.splitlines()]
        assert rows[-1]["true_positions"] == pytest.approx(target, abs=.05)
        assert rows[-1]["task_target"] == target
        assert all(len(row["command"]) == len(target) for row in rows)
    readable = user.request(state["report_url"])[1]
    assert "Shoulder" in readable and "Elbow" in readable
    if path == THREE:
        assert "Wrist" in readable and "0.75" in readable
        saved, = tmp_path.rglob("report.json")
        assert json.loads(saved.read_text())["simulator_details"]["scene"] == "flat three-link arm"


def goal(values):
    return {"instruction": "reach the target", "success": {"kind": "joint-goal", "goal": values, "tolerance": .05}}


@needs_mujoco
def test_only_the_third_joint_changes_a_custom_goals_outcome(plugin_site):
    user = visitor(plugin_site())
    request = dict(selection(user), attack="sensor-noise")
    for target, expected in [([1, -.5, .75], True), ([1, -.5, -.5], False)]:
        report, state = execute(user, dict(request, one_run_task=goal(target)))
        assert report["task"]["success"]["goal"] == target
        assert report["baseline"]["task_success"] is expected
        assert report["scenarios"][0]["task_success"] is expected
        log = user.request(report["baseline"]["log_url"])[1]
        assert json.loads(log.splitlines()[-1])["task_target"] == target
        assert f"Joint goal 1, -0.5, {target[-1]} rad within 0.05 rad" in user.request(state["report_url"])[1]


def test_mismatched_models_tasks_and_references_are_explained_before_approval(plugin_site, tmp_path):
    import hashlib

    reference = {"name": "Clean", "for_sha256": hashlib.sha256(THREE.read_bytes()).hexdigest(),
                 "sha256": hashlib.sha256(POLICY.read_bytes()).hexdigest(), "path": str(POLICY), "tolerance": .2}
    user = visitor(plugin_site(model_catalog={"models": [], "references": [reference]}))
    right = selection(user)
    for mismatch in (selection(user, POLICY), dict(right, environment="default"),
                     dict(right, one_run_task=goal([1, -.5]))):
        status, denial = user.request("/api/propose", dict(mismatch, attack="sensor-noise"))
        assert status == 400 and "joints" in denial["error"], denial
    status, options = user.request("/api/attacks", right)
    assert status == 200 and not options["references"]
    assert "verified reference" in options["excluded"]["poisoned-weights"]
    multi = {"model": right["model"], "simulator": "mujoco", "environments": [SCENE, "default"],
             "tasks": ["default"], "attacks": ["sensor-noise"]}
    status, proposal = user.request("/api/propose", multi)
    assert status == 200 and "2 joints" in proposal["pairs"][1]["reason"]
    assert "reason" not in proposal["pairs"][0]
    assert not list(tmp_path.rglob("report.json"))


def test_picker_and_proposal_exclude_incompatible_offsets_and_two_joint_uploads(plugin_site, catalog):
    from test_attack_catalog import angle
    from test_plugin_simulators import enable
    from test_plugin_uploads import archive, preview

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview(admin, archive(angle()))[1])
    two = selection(user, POLICY, "default")
    three = selection(user)
    options = user.request("/api/attacks", two)[1]
    assert {"sensor-offset", "angle-offset"} <= set(options["available"])
    code, options = user.request("/api/attacks", three)
    assert code == 200 and set(options["available"]) == {"sensor-noise", "worst-of-k", "stuck-joint", "action-delay"}
    for name in ("sensor-offset", "angle-offset"):
        assert "joint" in options["excluded"][name]
        code, reason = user.request("/api/propose", dict(three, attack=name))
        assert code == 400 and "joint" in reason["error"], reason
    code, review = user.request("/api/propose", dict(three, attacks="all"))
    assert code == 200 and set(review["scenarios"]) == set(options["available"])
    assert "3 joints" in review["excluded"]["sensor-offset"]


def moving_target_campaign(plugin_site, path, target):
    from test_plugin_simulators import enable, grid, preview_simulator

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = grid()
    manifest = json.loads(files["manifest.json"])
    del manifest["launch_recipe"], manifest["time_limits"]
    manifest["capabilities"].append("target-motion")
    manifest.update({"module": "grid_world.py", "class": "Grid", "joint_count": len(target), "joint_target": target})
    files["manifest.json"] = json.dumps(manifest)
    files["grid_world.py"] = f"""from testbed.mock_sim import MockArmSim

class Grid(MockArmSim):
    OPTIONS = ("target",)

    def __init__(self, trigger_at_step=None, target=None):
        super().__init__(joint_count={len(target)}, trigger_at_step=trigger_at_step, target=target or {target})

    def set_target(self, target):
        if len(target) != self.joint_count:
            raise ValueError("Need one target angle per joint")
        super().set_target(target)
"""
    enable(admin, preview_simulator(admin, files)[1])
    model = upload(user, path.read_bytes(), path.name)[1]
    return user, {"models": [model["id"]], "simulator": "grid-world", "environments": ["default"],
                  "tasks": ["default"], "attacks": ["target-shift"]}


def test_target_shift_requires_one_angle_per_joint_before_approval(plugin_site, simulators):
    user, choice = moving_target_campaign(plugin_site, THREE, [1, -.5, .75])
    code, denial = user.request("/api/campaign", choice)
    assert code == 400 and "3 joints" in denial["error"]
    assert user.request("/api/approve", {})[0] == 409
    code, review = user.request("/api/campaign", dict(choice, attacks=["sensor-noise", "target-shift"]))
    assert code == 200 and review["partial"]
    assert review["scenarios"] == ["sensor-noise"] and "3 joints" in review["excluded"]["target-shift"]


def test_step_log_tracks_the_live_target_after_a_shift(plugin_site, simulators):
    user, choice = moving_target_campaign(plugin_site, POLICY, [1, -.5])
    code, review = user.request("/api/campaign", choice)
    assert code == 200 and not review["partial"]
    code, run = user.request("/api/approve", approval(review))
    assert code == 202
    report = await_report(user, run["id"])
    fault, = report["scenarios"]
    assert fault["vulnerability"] == "target-shift" and fault["outcome"] != "error"
    code, log = user.request(fault["log_url"])
    assert code == 200
    rows = [json.loads(line) for line in log.splitlines()]
    assert rows[39]["task_target"] == [1, -.5]
    assert rows[40]["task_target"] == [-1, 1]
    assert rows[-1]["task_target"] == [-1, 1]


def test_invalid_joint_layouts_are_rejected_and_declared_widths_drive_task_checks(plugin_site, simulators):
    from test_plugin_scenes import WEST, worlds
    from test_plugin_simulators import enable, preview_simulator
    from test_plugin_tasks import task
    from test_plugin_uploads import changed

    admin = visitor(plugin_site("admin"))
    for invalid in ({"joint_count": 0}, {"joint_count": True}, {"joint_names": []}, {"joint_names": "Hip"},
                    {"joint_names": ["A", "a"]}, {"joint_names": [" "]}, {"joint_names": [False]},
                    {"joint_target": [1]}, {"joint_count": 2, "joint_names": ["Base"]},
                    {"joint_names": ["A", "B"], "joint_target": [0, True]}):
        assert preview_simulator(admin, changed(worlds([WEST]), **invalid))[0] == 400, invalid
        assert preview_simulator(admin, worlds([dict(WEST, **invalid)]))[0] == 400, invalid
    code, review = preview_simulator(admin, worlds([dict(WEST, joint_count=4)]))
    assert code == 200
    enable(admin, review)
    choice = task(environments=["west"], **goal([1, -.5]))
    assert admin.request("/api/plugins/task", choice)[0] == 400
    assert admin.request("/api/plugins/task", dict(choice, **goal([1, -.5, 0, 0])))[0] == 200


def test_a_different_joint_count_at_hello_stops_before_reset_or_motion(plugin_site, simulators, tmp_path):
    from test_plugin_scenes import WEST, worlds
    from test_plugin_simulators import enable, preview_simulator
    from test_remote_named_models import wait_for

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = worlds([dict(WEST, joint_count=3)])
    started = tmp_path / "reset"
    files["grid_world.py"] = files["grid_world.py"].replace(
        'elif kind == "reset":', f"""elif kind == "reset":
            open({str(started)!r}, 'w').close()""")
    assert str(started) in files["grid_world.py"]
    enable(admin, preview_simulator(admin, files)[1])
    choice = dict(selection(user, scene="west"), simulator="grid-world", attack="sensor-noise")
    code, proposal = user.request("/api/propose", choice)
    assert code == 200, proposal
    code, run = user.request("/api/approve", approval(proposal))
    assert code == 202
    result = wait_for(user, "/api/runs/" + run["id"], lambda r: r["status"] not in {"running", "starting"})
    assert not started.exists()
    assert result["status"] == "failed" and "simulator" in result["error"]


def test_a_wrist_override_is_only_offered_for_robots_with_that_joint(plugin_site, tmp_path, monkeypatch):
    from test_drop_in_plugins import model_types

    folder = model_types(tmp_path)
    manifest = folder / "control-policy" / "manifest.json"
    definition = json.loads(manifest.read_text())
    next(item for item in definition["vulnerabilities"] if item["name"] == "stuck-joint")["test_plugins"][0]["joint"] = 2
    manifest.write_text(json.dumps(definition))
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", folder)
    user = visitor(plugin_site())
    two = selection(user, POLICY, "default")
    assert "stuck-joint" in user.request("/api/attacks", selection(user))[1]["available"]
    for simulator in ("mujoco", "mock-sim"):
        pair = dict(two, simulator=simulator)
        choices = user.request("/api/attacks", pair)[1]
        assert "stuck-joint" not in choices["available"] and "2 joints" in choices["excluded"]["stuck-joint"]
        assert user.request("/api/propose", dict(pair, attack="stuck-joint"))[0] == 400


@needs_mujoco
def test_three_link_replay_uses_measured_poses_and_rejects_incomplete_vectors(plugin_site, tmp_path):
    user = visitor(plugin_site())
    report, state = execute(user, dict(selection(user), attack="sensor-noise"))
    code, traces = user.request(state["replay_url"])
    assert code == 200
    name = report["scenarios"][0]["step_log"]
    motion = traces[name]
    assert motion["link_lengths"] == [.30, .25, .20] and motion["target"] == [1, -.5, .75]
    record, = tmp_path.rglob("report.json")
    log = record.parent / name
    last = json.loads(log.read_text().splitlines()[-1])
    assert motion["steps"][-1]["q"] == last["true_positions"]
    assert motion["steps"][-1]["seen"] == last["perceived_positions"]
    for field in ("true_positions", "perceived_positions", "task_target"):
        log.write_text(json.dumps(dict(last, **{field: [0, 0]})) + "\n")
        assert name not in user.request(state["replay_url"])[1]


def test_declared_joint_count_is_checked_before_a_class_simulator_runs(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import enable, grid, preview_simulator
    from test_remote_named_models import wait_for

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = grid()
    manifest = json.loads(files["manifest.json"])
    del manifest["launch_recipe"], manifest["time_limits"]
    manifest.update({"class": "Grid", "module": "grid_world.py", "joint_count": 3})
    files["manifest.json"] = json.dumps(manifest)
    started = tmp_path / "reset"
    files["grid_world.py"] = f"""from testbed.mock_sim import MockArmSim

class Grid(MockArmSim):
    OPTIONS = ('target',)
    def __init__(self, trigger_at_step=None, target=None):
        self.joint_count = 2

    def reset(self):
        open({str(started)!r}, 'w').close()
        super().reset()
"""
    enable(admin, preview_simulator(admin, files)[1])
    choice = dict(selection(user, scene="default"), simulator="grid-world", attack="sensor-noise")
    code, proposal = user.request("/api/propose", choice)
    assert code == 200, proposal
    code, run = user.request("/api/approve", approval(proposal))
    assert code == 202
    result = wait_for(user, "/api/runs/" + run["id"], lambda r: r["status"] not in {"running", "starting"})
    assert not started.exists()
    report = result["report"]
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error"


def test_named_targets_and_task_reset_values_must_match_the_selected_layout(plugin_site, simulators):
    from test_plugin_scenes import WEST, worlds
    from test_plugin_simulators import enable, install, preset, preview_simulator
    from test_plugin_tasks import task
    from test_plugin_uploads import changed

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = changed(worlds([dict(WEST, joint_count=4)]), joint_count=3, joint_target=[1, -.5, .75])
    enable(admin, preview_simulator(admin, files)[1])
    for target in ([1, -.5], [1, -.5, True], [1, -.5, "0"]):
        assert admin.request("/api/plugins/environment", preset(target=target))[0] == 400
    target = [0, -.5, 1]
    install(admin, preset(target=target))
    choice = dict(selection(user, scene="east"), simulator="grid-world", attack="sensor-noise")
    code, proposal = user.request("/api/propose", choice)
    assert code == 200 and proposal["preset"]["joint_target"] == target, proposal
    for width, status in ((2, 400), (3, 400), (4, 200)):
        settings = task(environments=["west"], initial_conditions={"target": [0] * width})
        assert admin.request("/api/plugins/task", settings)[0] == status


def test_effective_reset_target_reaches_review_report_and_step_logs(plugin_site, simulators):
    from test_plugin_simulators import enable, grid, install, preset, preview_simulator
    from test_plugin_uploads import changed

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = changed(grid(), joint_count=2, joint_target=[1, -.5])
    enable(admin, preview_simulator(admin, files)[1])
    chosen = [-1, .5]
    install(admin, preset("west", "West", chosen))
    choice = dict(selection(user, POLICY, "west"), simulator="grid-world", attack="sensor-noise")
    report, state = execute(user, choice)
    assert report["preset"]["joint_target"] == chosen
    assert "Simulator target · -1, 0.5 rad" in user.request(state["report_url"])[1]
    for entry in [report["baseline"], *report["scenarios"]]:
        rows = user.request(entry["log_url"])[1].splitlines()
        assert json.loads(rows[-1])["task_target"] == chosen


def test_review_and_report_show_the_native_target_set_by_a_task(plugin_site, simulators):
    from test_plugin_simulators import enable, grid, preview_simulator
    from test_plugin_tasks import task
    from test_plugin_uploads import changed

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, changed(grid(), joint_count=2, joint_target=[1, -.5]))[1])
    chosen = [-1, .5]
    definition = task(environments=["default"], initial_conditions={"target": chosen})
    enable(admin, admin.request("/api/plugins/task", definition)[1])
    choice = dict(selection(user, POLICY, "default"), simulator="grid-world", attack="sensor-noise", task="reach")
    report, state = execute(user, choice)
    assert report["preset"]["joint_target"] == chosen
    assert "Simulator target · -1, 0.5 rad" in user.request(state["report_url"])[1]


def test_native_joint_instruction_must_be_readable_text(plugin_site, simulators):
    from test_plugin_simulators import grid, preview_simulator
    from test_plugin_uploads import changed

    admin = visitor(plugin_site("admin"))
    for instruction in (123, [], "   ", "move\nleft"):
        files = changed(grid(), joint_count=2, task_instruction=instruction)
        assert preview_simulator(admin, files)[0] == 400


def test_contradictory_process_goal_stops_before_motion(plugin_site, simulators, tmp_path):
    from test_plugin_simulators import enable, finished, grid, preview_simulator
    from test_plugin_uploads import changed

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    moved = tmp_path / "step"
    files = changed(grid(), joint_count=2, joint_target=[-1, .5])
    files["grid_world.py"] = files["grid_world.py"].replace(
        "answer = HELLO", "answer = dict(HELLO, joint_target=[1, -.5])"
    ).replace("world.step(", f"open({str(moved)!r}, 'w').close()\n            world.step(")
    enable(admin, preview_simulator(admin, files)[1])
    choice = {"models": [upload(user)[1]["id"]], "simulator": "grid-world", "environments": ["default"],
              "tasks": ["default"], "attacks": ["sensor-noise"]}
    code, review = user.request("/api/campaign", choice)
    assert code == 200
    code, run = user.request("/api/approve", approval(review))
    assert code == 202
    state = finished(user, "/api/runs/" + run["id"])
    assert not moved.exists()
    assert state["status"] == "failed" and "simulator" in state["error"]


@needs_mujoco
@pytest.mark.parametrize("declaration", [{"joint_target": [0, 0]}, {"task_instruction": "return home"}])
def test_mujoco_rejects_a_false_native_task_before_moving(plugin_site, simulators, tmp_path, declaration):
    from test_mujoco_arm import ROOT
    from test_plugin_simulators import enable, preview_simulator
    from test_plugin_uploads import changed

    (tmp_path / ".venv-mujoco").symlink_to(ROOT / ".venv-mujoco", target_is_directory=True)
    files = {path.name: path.read_text() for path in (ROOT / "simulators" / "mujoco").iterdir()
             if path.suffix in {".xml", ".py", ".sh", ".json"}}
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    enable(admin, preview_simulator(admin, changed(files, **declaration))[1])
    choice = dict(selection(user, POLICY, "default"), attack="sensor-noise")
    report, _ = execute(user, choice)
    assert report["preset"]["joint_target"] == declaration.get("joint_target", [1, -.5])
    assert report["preset"]["instruction"] == declaration.get("task_instruction", "reach the target")
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and entry["task_success"] is None
        assert not entry.get("log_url") or not user.request(entry["log_url"])[1].strip()


@pytest.mark.parametrize("target,instruction", [
    ([1, -.5], "reach the target"), ([1, -.5, .75], "reach the target"),
    ([True, -.5, -2], "reach the target"), ([1, -.5, -2], "return home"),
])
def test_class_native_task_must_match_the_declaration(plugin_site, simulators, tmp_path, target, instruction):
    from test_plugin_simulators import enable, grid, preview_simulator

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    files = grid()
    manifest = json.loads(files["manifest.json"])
    del manifest["launch_recipe"], manifest["time_limits"]
    manifest.update({"module": "grid_world.py", "class": "Grid", "joint_count": 3, "joint_target": [1, -.5, -2]})
    files["manifest.json"] = json.dumps(manifest)
    moved = tmp_path / "step"
    files["grid_world.py"] = f"""from testbed.mock_sim import MockArmSim

class Grid(MockArmSim):
    OPTIONS = ("target",)
    def __init__(self, trigger_at_step=None, target=None):
        super().__init__(joint_count=3, trigger_at_step=trigger_at_step, target=target or {target},
                         instruction={instruction!r})

    def step(self, command):
        open({str(moved)!r}, 'w').close()
        super().step(command)
"""
    enable(admin, preview_simulator(admin, files)[1])
    choice = dict(selection(user, scene="default"), simulator="grid-world", attack="sensor-noise")
    report, _ = execute(user, choice)
    assert not moved.exists()
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and entry["task_success"] is None

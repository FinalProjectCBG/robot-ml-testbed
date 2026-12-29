"""#73. Read recorded arm motion through the browser's existing live-view endpoint."""

import json

from test_chat_agent import call, request, say
from test_chat_ui import http, private_secrets, ui, wait_for_run  # noqa: F401
from test_mujoco_arm import EXAMPLE, pytestmark as needs_mujoco


def recorded(ui, **options):
    base, _, app = ui(call("propose_request", request=request(**options)), say("Approve."), say("Finished."))
    proposal = http("POST", base + "/api/message", {"text": "Test my arm."})[1]["proposal"]
    status, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    assert status == 200, started
    run_id = started["run"]
    run = wait_for_run(base, run_id)
    assert run["state"] == "done", run["error"]
    logs = {e["vulnerability"]: e["step_log"] for e in run["events"] if e["kind"] == "scenario"}

    def read(scenario):
        status, live = http("GET", f"{base}/api/runs/{run_id}/live?replay=1&log={logs[scenario]}")
        assert status == 200
        return live

    return read, {name: app.run_file(run_id, log) for name, log in logs.items()}


def test_replay_preserves_the_actual_steps_and_what_the_sensor_showed(ui):
    read, logs = recorded(ui, environment_options={"mock-sim": {"target": [0.5, 0.25]}})
    baseline = read("baseline")["replay"]
    assert baseline["target"] == [0.5, 0.25]
    assert baseline["steps"][0] == {"step": 0, "phase": "model", "q": [0.0, 0.0],
                                    "active": False, "violations": []}
    offset = read("sensor-offset")["replay"]
    assert offset["steps"][0]["seen"] == [-2.0, 0.0]
    assert offset["steps"][0]["active"] is True
    log = [json.loads(line) for line in logs["sensor-offset"].read_text().splitlines()]
    violation = next(s for s in log if s["violations"])
    recorded_step = next(s for s in offset["steps"] if s["step"] == violation["step"])
    assert recorded_step["violations"] == violation["violations"] == ["position"]
    assert recorded_step["q"] == violation["true_positions"]


@needs_mujoco
def test_mujoco_replay_keeps_braking_steps_separate_from_the_attack(ui):
    process = json.loads(EXAMPLE.read_text())["environment_process"]
    read, _ = recorded(ui, environment_process=process, safe_state={"max_time": 0.5})
    live = read("sensor-offset")
    assert live["replay"]["target"] == [1.0, -0.5]
    steps = live["replay"]["steps"]
    braking = [s for s in steps if s["phase"] == "fallback"]
    assert braking and all(s["active"] is False for s in braking)
    assert any("position" in s["violations"] and s["q"][0] > 2.6 for s in braking)


def test_a_process_named_mujoco_arm_with_different_physics_keeps_the_original_view(ui):
    from test_environment_process import environment_process

    read, _ = recorded(ui, environment_process=environment_process(name="mujoco-arm"))
    live = read("baseline")
    assert live["view"] == "arm" and live["steps"] and "replay" not in live


def test_replay_marks_actual_override_window_and_changed_target(ui):
    read, logs = recorded(ui, scenarios=["stuck-joint", "target-shift"], metadata={
        "reasons": {"stuck-joint": "Hold one joint.", "target-shift": "Move the target."}})
    override = read("stuck-joint")["replay"]["steps"]
    assert [s["step"] for s in override if s["active"]] == list(range(20, 60))
    assert override[19]["active"] is False and override[60]["active"] is False
    shifted = read("target-shift")["replay"]
    assert shifted["target"] == [1.0, -0.5]
    assert shifted["steps"][39]["active"] is False
    assert shifted["steps"][40]["active"] is True
    assert shifted["steps"][-1]["target"] == [-1.0, 1.0]
    record = json.loads(logs["target-shift"].read_text().splitlines()[40])
    assert record["task_target"] == [-1.0, 1.0] and record["scenario_active"] is True


def test_missing_or_invalid_records_do_not_create_a_3d_scene_or_lose_the_report(ui):
    read, logs = recorded(ui)
    baseline = logs["baseline"]
    first = json.loads(baseline.read_text().splitlines()[0])
    for broken in ({"true_positions": None}, {"true_positions": [0.0]}, {"true_positions": [True, 0]}, {"step": -1},
                   {"true_positions": [0.0, float("nan")]}, {"perceived_positions": ["bad", 1]},
                   {"task_target": [0, None]}, {"phase": "no model"}, {"violations": [{"x": 0}]}):
        baseline.write_text(json.dumps(dict(first, **broken)) + "\n")
        live = read("baseline")
        assert live["view"] == "arm" and "replay" not in live
        assert "NaN" not in json.dumps(live)
    baseline.write_text(json.dumps(first) + "\n" + json.dumps(first) + "\n")
    assert "replay" not in read("baseline")
    baseline.write_text("")
    assert "replay" not in read("baseline")


@needs_mujoco
def test_mujoco_never_inherits_the_unused_mock_target(ui):
    process = json.loads(EXAMPLE.read_text())["environment_process"]
    read, _ = recorded(ui, environment_process=process,
                       environment_options={"mock-sim": {"target": [-1, -1]}})
    assert read("baseline")["replay"]["target"] == [1.0, -0.5]


def test_trigger_activity_follows_the_observation_and_an_unsignalled_model_has_no_window(ui):
    from test_control_policy_vulnerabilities import BACKDOORED, CLEAN

    read, _ = recorded(ui, model=BACKDOORED, reference={"model": CLEAN, "tolerance": 0.2},
                       scenarios=["backdoor-trigger", "poisoned-weights"],
                       overrides={"backdoor-trigger": {"trigger": {"at_step": 7}}},
                       metadata={"reasons": {"backdoor-trigger": "Trigger.", "poisoned-weights": "Model."}})
    triggered = read("backdoor-trigger")["replay"]["steps"]
    assert triggered[6]["active"] is False and triggered[7]["active"] is True
    assert read("poisoned-weights")["replay"]["steps"][0]["active"] is None

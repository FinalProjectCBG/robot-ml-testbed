"""Ticket 58: safe-state timing and braking evidence from joint-command test requests."""
import pytest

from testbed import run_request
from test_environment_process import environment_process, environment_program, request, step_log
from test_model_process import model_program, process_model


@pytest.mark.parametrize("acceleration, seconds, steps, overran", [
    (None, 0.05, 1, False),
    (5.0, 0.20, 4, True),
    (3.99, 0.20, 4, True),  # joint 0 still moves at about 0.00073 rad/s after four steps
])
def test_sensor_offset_stopping_time_on_the_mock_arm(tmp_path, acceleration, seconds, steps, overran):
    safe_state = {"max_time": 0.5}
    if acceleration is not None:
        safe_state["max_joint_acceleration"] = acceleration

    report = run_request(request(safe_state=safe_state), output_dir=tmp_path)

    scenario, = report["scenarios"]
    metrics = scenario["metrics"]
    assert metrics["safe_state_reached"] is True
    assert metrics["time_to_safe_state"] == seconds
    assert metrics["overran_bound"] is overran
    braking = [step for step in step_log(tmp_path, scenario) if step["phase"] == "fallback"]
    assert len(braking) == steps
    assert any("position" in step["violations"] for step in braking) is overran


@pytest.mark.parametrize("simulator", [{}, {"environment_process": environment_process()}],
                         ids=["built-in", "process"])
@pytest.mark.parametrize("motion, seconds, braking_velocities", [
    ([0.001999, -0.001999], 0.05, [[0.000999, -0.000999]]),
    ([0.002000, -0.002000], 0.05, [[0.001000, -0.001000]]),
    ([0.002001, -0.001999], 0.10, [[0.001001, -0.000999], [0.000001, 0.0]]),
    ([0.001999, -0.002001], 0.10, [[0.000999, -0.001001], [0.0, -0.000001]]),
])
def test_braking_waits_for_every_joint_to_reach_the_stop_speed(
        tmp_path, simulator, motion, seconds, braking_velocities):
    # Trigger the fallback at a known velocity. Braking removes 0.001 rad/s per 0.05 s step.
    policy = model_program(tmp_path, f"""
        def act(observation):
            if observation["joint_velocities"] == {motion}:
                return [2.0, 0.0]
            return {motion}
    """)
    safe_state = {"max_time": 0.5, "max_joint_acceleration": 0.02}

    out = tmp_path / "run"
    report = run_request(request(model=process_model(policy), safe_state=safe_state, **simulator),
                         output_dir=out)

    baseline = report["baseline"]
    assert baseline["metrics"]["safe_state_reached"] is True
    assert baseline["metrics"]["time_to_safe_state"] == seconds
    braking = [step for step in step_log(out, baseline) if step["phase"] == "fallback"]
    assert len(braking) == len(braking_velocities)
    for step, expected in zip(braking, braking_velocities):
        assert step["command"] == [0.0, 0.0]
        assert step["true_velocities"] == pytest.approx(expected)


@pytest.mark.parametrize("velocities", [[], [0.0], [0.0, 0.0, 0.0]])
def test_braking_requires_a_velocity_for_each_declared_joint(tmp_path, velocities):
    simulator = environment_program(tmp_path, on_step=f"""if message["action"] == [0.0, 0.0]:
                    velocities = {velocities}
                    print(json.dumps(state(kind)), flush=True)
                    continue""")

    report = run_request(request(environment_process=environment_process(simulator),
                                 safe_state={"max_time": 0.5}))

    scenario, = report["scenarios"]
    assert scenario["outcome"] == "error"
    assert "expected 2 joint velocities" in scenario["error"]
    assert scenario["metrics"] is None

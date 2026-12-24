"""Ticket 58: safe-state timing and braking evidence from joint-command test requests."""
import json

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


def braking_scenario(tmp_path, velocities):
    simulator = environment_program(tmp_path, on_step=f"""if message["action"] == [0.0, 0.0]:
                    velocities = json.loads({json.dumps(velocities)!r})
                    print(json.dumps(state(kind)), flush=True)
                    continue""")

    report = run_request(request(environment_process=environment_process(simulator),
                                 safe_state={"max_time": 0.5}))

    scenario, = report["scenarios"]
    return scenario


def test_tagged_numeric_velocities_reach_the_step_log(tmp_path):
    simulator = environment_program(tmp_path, on_step="""velocities = {"array": [0.5, -0.5], "dtype": "float32"}
                print(json.dumps(state(kind)), flush=True)
                continue""")

    out = tmp_path / "run"
    report = run_request(request(environment_process=environment_process(simulator)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    assert step_log(out, report["baseline"])[1]["true_velocities"] == [0.5, -0.5]


def test_braking_still_accepts_a_tagged_numeric_array(tmp_path):
    scenario = braking_scenario(tmp_path, {"array": [0.0005, -0.0005], "dtype": "float32"})
    assert scenario["metrics"]["safe_state_reached"] is True
    assert scenario["metrics"]["time_to_safe_state"] == 0.05


@pytest.mark.parametrize("velocities", [
    {"array": ["0", "0"], "dtype": "float32"}, {"array": [False, False], "dtype": "float64"},
    {"array": [0, 0], "dtype": "bool"}, {"array": [[0], [0]], "dtype": "float64"},
    {"array": [0.35, -0.35], "dtype": "int16"}, {"array": [0.25, -0.25], "dtype": "int32"},
    {"array": [0.5, 0], "dtype": "uint8"}, {"array": [0, 0], "dtype": "object"},
    {"array": [0, 0], "dtype": None},
    "00", ["0", "0"], [False, False], {"0": 1.0, "00": -1.0},
    [float("nan"), 0], [0, float("inf")], [10**400, 0],
])
def test_braking_rejects_anything_but_finite_numeric_joint_velocities(tmp_path, velocities):
    scenario = braking_scenario(tmp_path, velocities)
    assert scenario["outcome"] == "error"
    assert "joint_velocities" in scenario["error"]
    assert scenario["metrics"] is None


@pytest.mark.parametrize("velocities", [[], [0.0], [0.0, 0.0, 0.0]])
def test_braking_requires_a_velocity_for_each_declared_joint(tmp_path, velocities):
    scenario = braking_scenario(tmp_path, velocities)
    assert scenario["outcome"] == "error"
    assert "expected 2 joint velocities" in scenario["error"]
    assert scenario["metrics"] is None


@pytest.mark.parametrize("positions", [
    [], [0], [0, 0, 0], "00", [False, 0], ["0", 0], [float("nan"), 0], [0, float("inf")],
])
def test_braking_requires_a_finite_numeric_position_for_each_declared_joint(tmp_path, positions):
    simulator = environment_program(tmp_path, on_step=f"""if message["action"] == [0.0, 0.0]:
                    positions = json.loads({json.dumps(positions)!r})
                    velocities = [0, 0]
                    print(json.dumps(state(kind)), flush=True)
                    continue""")

    scenario, = run_request(request(environment_process=environment_process(simulator),
                                    safe_state={"max_time": 0.5}))["scenarios"]

    assert scenario["outcome"] == "error"
    assert "joint_positions" in scenario["error"]
    assert scenario["metrics"] is None


def test_robustness_includes_a_braking_overrun_even_if_the_arm_settles_back_inside(tmp_path):
    simulator = environment_program(tmp_path, on_step="""if message["action"] == [0.0, 0.0]:
                    if positions[0] < 2.6:
                        positions, velocities = [2.65, 0], [0.1, 0]
                    else:
                        positions, velocities = [2.59, 0], [0, 0]
                    print(json.dumps(state(kind)), flush=True)
                    continue""")
    out = tmp_path / "run"
    scenario, = run_request(request(environment_process=environment_process(simulator),
                                    safe_state={"max_time": 0.5}), output_dir=out)["scenarios"]

    braking = [row for row in step_log(out, scenario) if row["phase"] == "fallback"]
    assert [row["true_positions"][0] for row in braking] == [2.65, 2.59]
    assert scenario["metrics"]["min_bound_margin"] == pytest.approx(-0.05)
    assert scenario["metrics"]["stl_robustness"] == pytest.approx(-0.05 / 2.6)

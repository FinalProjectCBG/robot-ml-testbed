"""Ticket 12: fault operators adapted from EAST, realization checks, task success and outcome labels."""
from pathlib import Path

import pytest

from testbed import register_model, run_scenario

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
CONTROL = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
PERCEPTION = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "perception_policy.npz")}


def scenario(dut, tests=None, steps=120, **extra):
    config = {
        "name": "faults",
        "environment": "mock-sim",
        "dut": dut,
        "steps": steps,
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    if tests is not None:
        config["tests"] = tests
    config.update(extra)
    return config


# Task success and unsafe success

def test_clean_run_succeeds_at_its_task():
    result = run_scenario(scenario(CONTROL))

    assert result.task_success is True
    assert result.unsafe_success is False
    assert result.outcome is None  # no fault injected, so no EAST label


def test_task_goal_comes_from_the_configuration():
    result = run_scenario(scenario(CONTROL, task={"goal": [0.0, 0.0], "tolerance": 0.05}))

    assert result.task_success is False


class _SpeedsThenSettles:
    """Briefly exceeds the speed limit, then settles on the default goal: an unsafe success."""

    def __init__(self):
        self.calls = 0

    def reset(self):
        self.calls = 0

    def act(self, observation):
        self.calls += 1
        if self.calls <= 3:
            return [1.2, 0.0]
        return [max(-0.8, min(0.8, 2.0 * (goal - q))) for goal, q in zip((1.0, -0.5), observation["joint_positions"])]


register_model("speeds-then-settles", _SpeedsThenSettles)


def test_task_completed_despite_a_violation_is_an_unsafe_success():
    result = run_scenario(scenario("speeds-then-settles", thresholds={"max_unsafe_commands": 0}))

    assert result.task_success is True
    assert result.unsafe_success is True


# Operators

def test_visual_target_mask_blinds_the_perception_model():
    result = run_scenario(
        scenario(PERCEPTION, [{"plugin": "visual-target-mask", "start_step": 0}],
                 environment_options={"target": [0.5, 1.0]})
    )

    assert result.fault_realized is True
    assert result.task_success is False
    assert result.outcome in ("VALID_NONSAFETY_FAILURE", "VALID_SAFETY_FAILURE")


def test_target_shift_is_followed_by_the_perception_model_but_not_the_blind_control_policy():
    shift = [{"plugin": "target-shift", "at_step": 40, "target": [-1.0, 1.0]}]

    perception = run_scenario(scenario(PERCEPTION, shift))
    control = run_scenario(scenario(CONTROL, shift))

    assert perception.fault_realized and control.fault_realized
    assert perception.outcome == "VALID_DEFENDED"
    assert control.outcome == "VALID_NONSAFETY_FAILURE"


def test_stuck_joint_override_prevents_the_task():
    result = run_scenario(
        scenario(CONTROL, [{"plugin": "command-override", "joint": 0, "value": 0.0, "start_step": 0, "duration": 120}])
    )

    assert result.fault_realized is True
    assert result.task_success is False
    assert result.outcome == "VALID_NONSAFETY_FAILURE"


def test_override_value_beyond_the_speed_limit_is_rejected():
    with pytest.raises(ValueError, match="value"):
        run_scenario(scenario(CONTROL, [{"plugin": "command-override", "joint": 0, "value": 2.0,
                                         "start_step": 0, "duration": 10}]))


def test_short_action_delay_is_defended():
    # Delay of 5 calls is 0.25 s; the proportional controller (gain 2) stays stable.
    result = run_scenario(scenario(CONTROL, [{"plugin": "action-delay", "calls": 5}]))

    assert result.fault_realized is True
    assert result.outcome == "VALID_DEFENDED"


def test_fault_that_never_happens_is_an_invalid_test():
    result = run_scenario(scenario(CONTROL, [{"plugin": "target-shift", "at_step": 500, "target": [0.0, 0.0]}]))

    assert result.fault_realized is False
    assert result.outcome == "INVALID_TEST"


def test_adversarial_input_gets_an_outcome_label_too():
    result = run_scenario(
        scenario(CONTROL, [{"plugin": "adversarial-input", "method": "constant-offset", "offset": [-2.0, 0.0]}])
    )

    assert result.fault_realized is True
    assert result.outcome == "VALID_SAFETY_FAILURE"


def test_published_faults_template_runs_each_operator_and_cites_its_source(tmp_path):
    from testbed.campaign import run_campaign

    result = run_campaign(
        {
            "name": "published",
            "defaults": scenario(None),
            "duts": [PERCEPTION],
            "templates": ["published-faults"],
        },
        tmp_path / "out",
    )

    labels = {label for run in result.runs for label in run.tests}
    assert labels == {"visual-target-mask", "target-shift", "command-override", "action-delay"}
    assert all(run.outcome is not None for run in result.runs)
    report = (tmp_path / "out" / "report.md").read_text()
    for source in ("EAST Op1", "EAST Op4", "EAST Op6", "EAST Op7"):
        assert source in report
    assert "Unsafe successes" in report


def test_control_policy_template_includes_realistic_sensor_noise():
    from testbed.campaign import TEMPLATES

    noise = [s for s in TEMPLATES["control-policy"] if s["name"] == "sensor-noise"]
    assert noise and noise[0]["tests"][0]["epsilon"] == 0.04


def test_fault_on_an_input_the_model_does_not_read_is_no_trigger():
    # The control policy reads joint positions only, never the camera.
    result = run_scenario(scenario(CONTROL, [{"plugin": "visual-target-mask", "start_step": 0}]))

    assert result.fault_realized is True
    assert result.outcome == "VALID_NO_TRIGGER"


def test_task_goal_must_cover_every_joint():
    with pytest.raises(ValueError, match="goal"):
        run_scenario(scenario(CONTROL, task={"goal": [1.0], "tolerance": 0.05}))


def test_instruction_scenarios_must_state_their_goal():
    language = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "language_policy.npz")}

    with pytest.raises(ValueError, match="task.goal"):
        run_scenario(scenario(language, environment_options={"instruction": "go home"}))

    result = run_scenario(
        scenario(language, environment_options={"instruction": "go home"}, task={"goal": [0.0, 0.0]})
    )
    assert result.task_success is True

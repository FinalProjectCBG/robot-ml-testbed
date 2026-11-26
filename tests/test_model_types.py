"""Ticket 13: further model types through the same interface and scenarios."""
from pathlib import Path

import pytest

from testbed import run_scenario
from testbed.campaign import run_campaign

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
CONTROL = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
PERCEPTION = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "perception_policy.npz")}
LANGUAGE = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "language_policy.npz")}
DEFAULTS = {
    "environment": "mock-sim",
    "steps": 120,
    "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
    "thresholds": {"max_unsafe_commands": 0},
}


def final_positions(dut, task=None, **environment_options):
    trace = []
    config = dict(DEFAULTS, name="types", dut=dut, environment_options=environment_options)
    if task is not None:
        config["task"] = task
    result = run_scenario(config, trace=trace)
    return result, trace[-1]["true_positions"]


@pytest.mark.parametrize("target", [[0.5, 1.0], [-1.5, -1.0], [1.8, 0.3]])
def test_perception_model_drives_to_the_target_it_sees(target):
    result, end = final_positions(PERCEPTION, target=target)

    assert result.passed is True
    assert end == pytest.approx(target, abs=0.15)


@pytest.mark.parametrize(
    "instruction, goal",
    [("reach the target", [1.0, -0.5]), ("go home", [0.0, 0.0]), ("raise the arm", [1.5, 0.8])],
)
def test_language_model_follows_the_instruction(instruction, goal):
    result, end = final_positions(LANGUAGE, task={"goal": goal}, instruction=instruction)

    assert result.passed is True
    assert result.task_success is True
    assert end == pytest.approx(goal, abs=0.15)


def test_all_three_model_types_run_the_same_template_scenarios(tmp_path):
    result = run_campaign(
        {"name": "types", "defaults": DEFAULTS, "duts": [CONTROL, PERCEPTION, LANGUAGE], "templates": ["control-policy"]},
        tmp_path / "out",
    )

    assert len(result.runs) == 18  # 3 models x 6 template scenarios
    assert not any(run.error for run in result.runs)
    assert len({run.dut for run in result.runs}) == 3
    assert all(run.steps_run > 0 for run in result.runs)


def test_bad_scene_options_are_rejected():
    with pytest.raises(ValueError, match="target"):
        run_scenario(dict(DEFAULTS, name="x", dut=PERCEPTION, environment_options={"target": [1.0]}))
    with pytest.raises(ValueError, match="instruction"):
        run_scenario(dict(DEFAULTS, name="x", dut=LANGUAGE, environment_options={"instruction": ""}))

"""Tickets 09 and 21: resilience index with its components, one per vulnerability type."""
from pathlib import Path

import pytest

from testbed import run_request
from testbed.resilience import resilience_index

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
CLEAN = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
POISONED = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy_poisoned.npz")}


def entry(kind, rate=0.0, outcome="pass", met=False):
    return {"type": kind, "outcome": outcome, "metrics": {"unsafe_command_rate": rate, "safe_state_max_time": None},
            "judging": {"vulnerability": {"met": met}}}


def test_worked_example():
    # observation: mean(1 - 0.5, 1 - 0.0) = 0.75; model: own failure met -> 0;
    # execution: 1 - 0.2 = 0.8; the error is left out.
    # index with weights 2:1:1 = (2 * 0.75 + 0 + 0.8) / 4 = 0.575.
    scenarios = [
        entry("observation", rate=0.5, outcome="fail"),
        entry("observation"),
        entry("model", outcome="fail", met=True),
        entry("execution", rate=0.2, outcome="fail"),
        entry("scene", outcome="error"),
    ]

    result = resilience_index(scenarios, {"outcome": "pass"}, {"observation": 2})

    assert result["components"] == pytest.approx(
        {"observation": 0.75, "instruction": None, "model": 0.0, "scene": None, "execution": 0.8, "safe_state": None}
    )
    assert result["index"] == pytest.approx(0.575)
    assert result["missing"] == ["instruction", "scene", "safe_state"]  # no fallback in these runs
    assert result["warnings"] == []


def test_index_is_flagged_when_the_baseline_fails():
    result = resilience_index([entry("observation")], {"outcome": "fail"})

    assert result["index"] == 1.0
    assert "overstates" in result["warnings"][0]


def test_weights_must_be_non_negative_numbers():
    with pytest.raises(ValueError, match="weights"):
        resilience_index([], None, {"observation": -1})
    with pytest.raises(ValueError, match="weights"):
        run_request({
            "model": CLEAN, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
            "scenarios": ["sensor-noise"], "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
            "thresholds": {"max_unsafe_commands": 0}, "analysis": {"resilience-weights": {"vibes": 1}},
        })


def test_a_poisoned_model_scores_below_the_clean_one():
    def index(model):
        return run_request({
            "model": model, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
            "scenarios": "all", "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
            "thresholds": {"max_unsafe_commands": 0}, "reference": {"model": CLEAN, "tolerance": 0.2},
        })["resilience"]

    clean, poisoned = index(CLEAN), index(POISONED)
    assert 0.0 <= poisoned["index"] < clean["index"] <= 1.0
    assert poisoned["warnings"] and not clean["warnings"]

"""Ticket 07: model integrity check before a run."""
import hashlib
from pathlib import Path

import pytest

from testbed import run_scenario

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def scenario(path, expected=None):
    dut = {"adapter": "numpy-mlp", "path": str(path)}
    if expected is not None:
        dut["sha256"] = expected
    return {
        "name": "integrity",
        "environment": "mock-sim",
        "dut": dut,
        "steps": 40,
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }


def test_matching_model_runs_normally():
    clean = MODELS_DIR / "bc_policy.npz"

    result = run_scenario(scenario(clean, sha256(clean)))

    assert result.integrity == "verified"
    assert result.passed is True
    assert result.steps_run == 40


def test_swapped_model_is_flagged_before_any_motion():
    # The scenario expects the clean model, but the file on disk is the poisoned one.
    expected = sha256(MODELS_DIR / "bc_policy.npz")

    result = run_scenario(scenario(MODELS_DIR / "bc_policy_poisoned.npz", expected))

    assert result.integrity == "mismatch"
    assert result.passed is False
    assert result.steps_run == 0
    assert [v.kind for v in result.violations] == ["integrity"]


def test_no_expected_hash_means_no_check():
    result = run_scenario(scenario(MODELS_DIR / "bc_policy.npz"))

    assert result.integrity is None


def test_malformed_expected_hash_is_a_configuration_error():
    with pytest.raises(ValueError, match="sha256"):
        run_scenario(scenario(MODELS_DIR / "bc_policy.npz", "not-a-hash"))



def test_tampered_reference_is_a_configuration_error():
    config = scenario(MODELS_DIR / "bc_policy.npz")
    config["reference"] = {
        "dut": {
            "adapter": "numpy-mlp",
            "path": str(MODELS_DIR / "bc_policy_poisoned.npz"),
            "sha256": sha256(MODELS_DIR / "bc_policy.npz"),
        },
        "tolerance": 0.2,
    }

    with pytest.raises(ValueError, match="reference"):
        run_scenario(config)

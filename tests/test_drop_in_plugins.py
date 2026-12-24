"""Drop-in test plugins and simulators (spec 1): one way to register them, whoever brings them.

Tests at the request seam: a plugin is registered or added, then a test request goes in and a report comes out.
"""
from pathlib import Path

import pytest

from testbed import run_request

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}


def request(scenarios="all", **extra):
    return dict({"model": CLEAN, "model_type": "control-policy", "test_level": "simulation", "runtime": "local",
                 "scenarios": scenarios, "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
                 "thresholds": {"max_unsafe_commands": 0}}, **extra)


# --- one way to register (ticket 73) -------------------------------------------------------------

def test_a_second_test_plugin_cannot_take_a_name_that_is_in_use():
    from testbed.plugins import TestPlugin, register_test_plugin

    class Impostor(TestPlugin):
        name = "adversarial-input"
        hook = "observation"

    with pytest.raises(ValueError, match="'adversarial-input' is already registered"):
        register_test_plugin(Impostor)

    [scenario] = run_request(request(["sensor-offset"]))["scenarios"]
    assert scenario["metrics"]["tests"] == ["adversarial-input:constant-offset"]  # still the built-in one's label


def test_a_second_simulator_cannot_take_a_name_that_is_in_use():
    from testbed.environments import register_environment
    from testbed.mock_sim import MockArmSim

    class Impostor:
        def __init__(self, **options):
            raise AssertionError("the impostor ran")

    for adapter in (Impostor, MockArmSim):  # another class, or the same one said to provide something else
        with pytest.raises(ValueError, match="'mock-sim' is already registered"):
            register_environment("mock-sim", adapter, level="simulation", capabilities={"joint-state", "joint-command"})

    report = run_request(request(["sensor-offset"]))
    assert report["environment"] == "mock-sim" and report["baseline"]["outcome"] == "pass"

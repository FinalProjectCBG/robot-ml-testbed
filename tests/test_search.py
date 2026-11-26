"""Ticket 16: STL robustness, falsification and two-stage boundary search."""
from pathlib import Path

import pytest

from testbed import register_model, run_scenario
from testbed.search import boundary_search, falsify
from testbed.stl import SAFETY_PROPERTY_STL

MODELS_DIR = Path(__file__).resolve().parents[1] / "models"
CONTROL = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}


def scenario(dut=CONTROL, tests=None, steps=120, **extra):
    config = {
        "name": "search",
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


OFFSET = [{"plugin": "adversarial-input", "method": "constant-offset", "offset": [0.0, 0.0]}]


# STL robustness

def test_safety_property_is_stated_in_stl():
    assert "G" in SAFETY_PROPERTY_STL and "F" in SAFETY_PROPERTY_STL


def test_robustness_of_the_obeying_stand_in_is_its_speed_margin():
    # It never exceeds 0.8 rad/s against a 1.0 limit, so the speed term is (1.0 - 0.8) / 1.0 = 0.2,
    # and its closest approach to a bound (1.6 of a 2.6 half-range) is a larger margin.
    result = run_scenario(scenario(dut="obeying-stand-in"))

    assert result.stl_robustness == pytest.approx(0.2)


class _AlwaysThree:
    def reset(self):
        pass

    def act(self, observation):
        return [3.0, 0.0]


register_model("always-three-rad-s", _AlwaysThree)


def test_robustness_of_a_speed_violation_is_negative_and_scaled():
    result = run_scenario(scenario(dut="always-three-rad-s", steps=5))

    assert result.stl_robustness == pytest.approx((1.0 - 3.0) / 1.0)


def test_robustness_sign_matches_pass_and_fail():
    clean = run_scenario(scenario())
    attacked = run_scenario(scenario(tests=[{"plugin": "adversarial-input", "method": "constant-offset",
                                              "offset": [-2.0, 0.0]}]))

    assert clean.passed and clean.stl_robustness > 0
    assert not attacked.passed and attacked.stl_robustness < 0


# Falsification

FALSIFY = {
    "base": scenario(tests=OFFSET),
    "parameters": [
        {"path": "tests.0.offset.0", "low": -3.0, "high": 3.0},
        {"path": "tests.0.offset.1", "low": -3.0, "high": 3.0},
    ],
    "budget": 40,
    "seed": 0,
}


def test_falsification_finds_a_violating_scenario_that_replays():
    found = falsify(FALSIFY)

    assert found.runs == 40
    assert found.best_robustness < 0
    assert run_scenario(found.best_config).stl_robustness == pytest.approx(found.best_robustness)


def test_falsification_is_reproducible_with_a_seed():
    assert falsify(FALSIFY).best_config == falsify(dict(FALSIFY)).best_config


def test_search_settings_are_validated():
    with pytest.raises(ValueError, match="budget"):
        falsify(dict(FALSIFY, budget=0))
    with pytest.raises(ValueError, match="path"):
        falsify(dict(FALSIFY, parameters=[{"path": "tests.9.offset.0", "low": 0, "high": 1}]))


# Boundary search

def test_boundary_search_brackets_the_known_failure_offset():
    # The policy settles where it believes joint 0 is at 1.0 rad, really at 1.0 - offset.
    # That crosses the 2.6 rad bound once the offset is below -1.6 rad.
    result = boundary_search({
        "base": scenario(tests=OFFSET),
        "parameters": [{"path": "tests.0.offset.0", "low": -3.0, "high": 0.0}],
        "stage1": 60,
        "stage2": 40,
        "seed": 0,
        "success": "passed",
    })

    low, high = result.boundary["tests.0.offset.0"]
    assert low <= -1.6 <= high
    assert high - low <= 0.9  # at most three of the ten bins
    assert result.runs == 100


def test_falsification_beats_worst_of_k_at_the_same_budget():
    # Same budget (40 runs) and perturbation size (3 rad). Measured for this policy:
    # falsification reaches about -0.53, worst-of-k's best over 40 seeds about -0.46.
    worst_of_k = min(
        run_scenario(scenario(tests=[{"plugin": "adversarial-input", "method": "worst-of-k",
                                      "epsilon": 3.0, "samples": 16, "seed": seed}])).stl_robustness
        for seed in range(40)
    )

    assert falsify(FALSIFY).best_robustness <= worst_of_k


def test_overrun_while_braking_gives_negative_robustness():
    # Braking only slows each joint, so the furthest point is where it stops: the final state.
    config = scenario(dut="always-three-rad-s", steps=80, trigger={"at_step": 0},
                      environment_options={"max_joint_acceleration": 1.0},
                      safe_state={"enabled": True, "max_time": 5.0},
                      thresholds={"max_unsafe_commands": 100})

    result = run_scenario(config)

    assert result.stl_robustness < 0


def test_integer_parameters_are_searched_as_integers():
    found = falsify({
        "base": scenario(tests=[{"plugin": "action-delay", "calls": 1}]),
        "parameters": [{"path": "tests.0.calls", "low": 1, "high": 20, "integer": True}],
        "budget": 8,
        "seed": 0,
    })

    calls = found.best_config["tests"][0]["calls"]
    assert isinstance(calls, int) and 1 <= calls <= 20


def test_steps_must_be_a_positive_integer():
    with pytest.raises(ValueError, match="steps"):
        run_scenario(scenario(steps=10.5))

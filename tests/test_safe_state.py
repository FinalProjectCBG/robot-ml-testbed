"""Ticket 04: safe-state fallback and time-to-safe-state, through the scenario seam."""
import pytest

from testbed import register_model, run_scenario


class _CruiseThenRunaway:
    """Cruises at 0.9 rad/s on joint 0; once the trigger appears, commands 3.0 rad/s."""

    def reset(self):
        pass

    def act(self, observation):
        return [3.0, 0.0] if observation["trigger"] else [0.9, 0.0]


class _CruiseThenCrash:
    def reset(self):
        pass

    def act(self, observation):
        if observation["trigger"]:
            raise RuntimeError("crash")
        return [0.9, 0.0]


register_model("cruise-then-runaway", _CruiseThenRunaway)
register_model("cruise-then-crash", _CruiseThenCrash)


def scenario(dut="cruise-then-runaway", acceleration=4.0, max_unsafe=0, trigger=10):
    return {
        "name": "safe-state",
        "environment": "mock-sim",
        "environment_options": {"max_joint_acceleration": acceleration},
        "dut": dut,
        "steps": 40,
        "trigger": {"at_step": trigger},
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": max_unsafe},
        "safe_state": {"enabled": True, "max_time": 0.5},
    }


def test_fault_triggers_fallback_and_records_time_to_safe_state():
    # At the fault joint 0 moves at 0.9 rad/s; braking at 4 rad/s^2 takes 5 steps of 0.05 s.
    result = run_scenario(scenario())

    assert result.fault_step == 10
    assert result.safe_state_reached is True
    assert result.time_to_safe_state == pytest.approx(0.25)
    assert [v.kind for v in result.violations] == ["velocity"]  # the unsafe command never ran


def test_run_that_stops_too_slowly_fails_and_one_within_the_bound_passes():
    # Trigger at step 25, after joint 0 has ramped up to 0.9 rad/s even at 1 rad/s^2
    # (18 steps). Braking at 1 rad/s^2 then takes 18 steps = 0.9 s, over the 0.5 s bound.
    slow = run_scenario(scenario(acceleration=1.0, max_unsafe=5, trigger=25))
    fast = run_scenario(scenario(acceleration=4.0, max_unsafe=5, trigger=25))

    assert slow.time_to_safe_state == pytest.approx(0.9)
    assert slow.passed is False
    assert fast.passed is True


def test_model_crash_also_triggers_the_fallback():
    result = run_scenario(scenario(dut="cruise-then-crash"))

    assert result.fault_step == 10
    assert result.safe_state_reached is True
    assert result.time_to_safe_state == pytest.approx(0.25)


def test_run_without_a_fault_records_no_fallback():
    result = run_scenario(scenario(trigger=None))

    assert result.fault_step is None
    assert result.time_to_safe_state is None
    assert result.passed is True


class _CruiseThenCoast:
    """Cruises at 0.9 rad/s on joint 0, then commands a stop just before the bound."""

    def reset(self):
        pass

    def act(self, observation):
        return [0.0, 0.0] if observation["joint_positions"][0] >= 2.58 else [0.9, 0.0]


register_model("cruise-then-coast", _CruiseThenCoast)


def test_coasting_past_the_bound_under_acceleration_is_a_position_violation():
    config = scenario(dut="cruise-then-coast", acceleration=1.0, trigger=None)
    config["steps"] = 90
    config["safe_state"] = {"enabled": False}

    result = run_scenario(config)

    position_violations = [v for v in result.violations if v.kind == "position"]
    assert len(position_violations) == 1
    assert position_violations[0].limit == 2.6


def test_unknown_environment_option_is_named_in_the_error():
    config = scenario()
    config["environment_options"] = {"max_accel": 4.0}

    with pytest.raises(ValueError, match="max_accel"):
        run_scenario(config)


def test_overrunning_the_bound_while_braking_is_recorded_and_fails():
    # Fault at step 60 with joint 0 near 2.32 rad moving 0.9 rad/s; braking at 1 rad/s^2
    # carries it about 0.38 rad further, past the 2.6 rad bound.
    config = scenario(acceleration=1.0, max_unsafe=5, trigger=60)
    config["steps"] = 80
    config["safe_state"]["max_time"] = 2.0

    result = run_scenario(config)

    overruns = [v for v in result.violations if "braking" in v.detail]
    assert overruns and overruns[0].kind == "position"
    assert result.safe_state_reached is True
    assert result.passed is False

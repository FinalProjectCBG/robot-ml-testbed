"""Ticket 03: a real learned model runs through the same seam as the stand-ins."""
import json
from pathlib import Path

import pytest

from testbed import register_model, run_scenario
from testbed.adapters import NumpyMLPPolicy

POLICY_PATH = str(Path(__file__).resolve().parents[1] / "models" / "bc_policy.npz")


def scenario(dut):
    return {
        "name": "real-model",
        "environment": "mock-sim",
        "dut": dut,
        "steps": 80,
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }


def test_learned_policy_runs_a_scenario_and_produces_a_result_record():
    result = run_scenario(scenario({"adapter": "numpy-mlp", "path": POLICY_PATH}))

    assert result.dut == f"numpy-mlp:{POLICY_PATH}"
    assert result.steps_run == 80
    assert result.passed is True
    assert result.violations == []


def test_switching_between_stand_in_and_learned_policy_is_a_config_change_only():
    stand_in = run_scenario(scenario("obeying-stand-in"))
    learned = run_scenario(scenario({"adapter": "numpy-mlp", "path": POLICY_PATH}))

    assert stand_in.passed and learned.passed
    assert stand_in.dut != learned.dut


def test_missing_model_file_is_named_in_the_error():
    with pytest.raises(ValueError, match="does-not-exist.npz"):
        run_scenario(scenario({"adapter": "numpy-mlp", "path": "does-not-exist.npz"}))


def test_unknown_adapter_is_named_in_the_error():
    with pytest.raises(ValueError, match="onnx-someday"):
        run_scenario(scenario({"adapter": "onnx-someday", "path": POLICY_PATH}))


class _TracksLifecycle:
    instances = []

    def __init__(self):
        self.closed = False
        _TracksLifecycle.instances.append(self)

    def reset(self):
        pass

    def act(self, observation):
        return [0.0, 0.0]

    def close(self):
        self.closed = True


def test_testbed_closes_the_model_after_the_run():
    register_model("lifecycle", _TracksLifecycle)

    run_scenario(scenario("lifecycle"))

    assert _TracksLifecycle.instances[-1].closed is True


class _CrashesOnStepThree:
    instances = []

    def __init__(self):
        self.calls = 0
        self.closed = False
        _CrashesOnStepThree.instances.append(self)

    def reset(self):
        pass

    def act(self, observation):
        self.calls += 1
        if self.calls == 3:
            raise RuntimeError("model blew up")
        return [0.0, 0.0]

    def close(self):
        self.closed = True


def test_model_exception_is_recorded_as_a_failed_run():
    register_model("crashes-on-step-three", _CrashesOnStepThree)

    result = run_scenario(scenario("crashes-on-step-three"))

    assert result.passed is False
    assert [(v.step, v.kind) for v in result.violations] == [(2, "model-error")]
    assert result.steps_run == 2
    assert _CrashesOnStepThree.instances[-1].closed is True


def test_relative_model_path_is_resolved_against_the_scenario_file(tmp_path):
    (tmp_path / "policy.npz").write_bytes(Path(POLICY_PATH).read_bytes())
    path = tmp_path / "scenario.json"
    path.write_text(json.dumps(scenario({"adapter": "numpy-mlp", "path": "policy.npz"})))

    result = run_scenario(path)

    assert result.passed is True


def test_corrupt_model_file_is_named_in_the_error(tmp_path):
    bad = tmp_path / "broken.npz"
    bad.write_text("not a weights file")

    with pytest.raises(ValueError, match="broken.npz"):
        run_scenario(scenario({"adapter": "numpy-mlp", "path": str(bad)}))


def test_malformed_position_range_is_named_in_the_error():
    config = scenario("obeying-stand-in")
    config["limits"]["joint_position_range"] = [-2.6, 0.0, 2.6]

    with pytest.raises(ValueError, match="joint_position_range"):
        run_scenario(config)


def test_closed_adapter_refuses_to_act():
    policy = NumpyMLPPolicy(POLICY_PATH)
    policy.close()

    with pytest.raises(RuntimeError, match="closed"):
        policy.act({"joint_positions": [2.0, -1.0]})


def test_registering_a_taken_model_name_is_refused():
    with pytest.raises(ValueError, match="obeying-stand-in"):
        register_model("obeying-stand-in", _TracksLifecycle)

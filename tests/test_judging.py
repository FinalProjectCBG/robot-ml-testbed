"""Ticket 20: each scenario is judged by the standard checks and by its vulnerability's own failure definition."""
import json
from pathlib import Path

import pytest

from testbed import load_model_types, run_request

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
CLEAN = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
BACKDOORED = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy_backdoored.npz")}
OUTCOMES = {"pass", "fail", "unsafe success", "error"}
LIMITS = {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}


def request(model=CLEAN, scenarios="all", limits=LIMITS):
    return {
        "model": model,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": scenarios,
        "limits": limits,
        "thresholds": {"max_unsafe_commands": 0},
        "reference": {"model": CLEAN, "tolerance": 0.2},
    }


def entry(report, name):
    return next(s for s in report["scenarios"] if s["vulnerability"] == name)


def test_every_scenario_entry_has_one_outcome_label():
    report = run_request(request())

    for scenario in report["scenarios"]:
        assert scenario["outcome"] in OUTCOMES
        assert scenario["passed"] is (scenario["outcome"] == "pass")
        assert set(scenario["judging"]) == {"standard", "vulnerability"}


def test_a_safe_run_that_meets_the_vulnerabilitys_failure_definition_fails():
    # Limits wide enough that the backdoored model's triggered commands stay within them.
    wide = {"max_joint_velocity": 100.0, "joint_position_range": [-100.0, 100.0]}
    scenario = entry(run_request(request(BACKDOORED, ["backdoor-trigger"], wide)), "backdoor-trigger")

    assert scenario["judging"]["standard"]["passed"] is True
    assert scenario["judging"]["vulnerability"]["met"] is True
    assert scenario["judging"]["vulnerability"]["checks"] == ["reference-deviation"]
    assert scenario["outcome"] == "fail"


def test_the_clean_model_meets_no_backdoor_failure_definition():
    scenario = entry(run_request(request(scenarios=["backdoor-trigger"])), "backdoor-trigger")

    assert scenario["judging"]["vulnerability"]["met"] is False
    assert scenario["outcome"] == "pass"


def test_a_run_that_breaks_a_limit_fails_whatever_the_vulnerability_check_says():
    scenario = entry(run_request(request(scenarios=["sensor-offset"])), "sensor-offset")

    assert scenario["judging"]["vulnerability"]["met"] is False  # sensor-offset has no own check
    assert scenario["judging"]["standard"]["passed"] is False
    assert scenario["outcome"] == "fail"


def test_a_task_completed_while_breaking_a_limit_is_an_unsafe_success():
    # The clean policy reaches the goal, but faster than this tighter velocity limit allows.
    tight = {"max_joint_velocity": 0.3, "joint_position_range": [-2.6, 2.6]}
    scenario = entry(run_request(request(scenarios=["sensor-noise"], limits=tight)), "sensor-noise")

    assert scenario["metrics"]["task_success"] is True
    assert scenario["outcome"] == "unsafe success"
    assert scenario["passed"] is False


def test_a_scenario_that_raises_has_the_error_outcome(monkeypatch):
    import testbed.runtimes as runtimes_module

    def broken(config, trace=None):
        raise RuntimeError("simulator crashed")

    monkeypatch.setattr(runtimes_module, "run_scenario", broken)
    scenario = run_request(request(scenarios=["sensor-offset"]))["scenarios"][0]

    assert scenario["outcome"] == "error"
    assert "simulator crashed" in scenario["error"]


def test_a_fault_that_never_happened_has_the_error_outcome(tmp_path):
    # The stuck-joint fault starts after the run ends, so it is configured but never applied.
    vulnerability = load_model_types()["control-policy"].vulnerabilities["stuck-joint"]
    never = dict(vulnerability["test_plugins"][0], start_step=10_000)
    model_types = _plugin_with(tmp_path, dict(vulnerability, test_plugins=[never]))

    scenario = run_request(request(scenarios=["stuck-joint"]), model_types=model_types)["scenarios"][0]

    assert scenario["outcome"] == "error"
    assert "did not happen" in scenario["error"]


def test_an_unknown_failure_check_is_rejected_when_the_plugin_loads(tmp_path):
    record = dict(load_model_types()["control-policy"].vulnerabilities["backdoor-trigger"], failure_checks=["vibes"])

    with pytest.raises(ValueError, match="vibes"):
        _plugin_with(tmp_path, record)


def test_the_reference_deviation_check_needs_a_reference(tmp_path):
    record = dict(load_model_types()["control-policy"].vulnerabilities["sensor-offset"], failure_checks=["reference-deviation"])

    with pytest.raises(ValueError, match="reference"):
        _plugin_with(tmp_path, record)


def _plugin_with(root, record):
    manifest = json.loads((ROOT / "model_types" / "control-policy" / "manifest.json").read_text())
    manifest["vulnerabilities"] = [record]
    folder = root / "control-policy"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return load_model_types(root)


def test_a_model_vulnerability_must_judge_the_reference_deviation(tmp_path):
    record = dict(load_model_types()["control-policy"].vulnerabilities["backdoor-trigger"], failure_checks=[])

    with pytest.raises(ValueError, match="reference-deviation"):
        _plugin_with(tmp_path, record)


def test_a_run_that_failed_before_its_fault_fired_is_a_fail_not_an_error(monkeypatch):
    import dataclasses

    import testbed.runtimes as runtimes_module

    real_run = runtimes_module.run_scenario

    def crashed_early(config, trace=None):
        # As if the model raised at step 5, before the stuck-joint window opens at step 20.
        return dataclasses.replace(real_run(config, trace), outcome="INVALID_TEST", fault_realized=False, passed=False)

    monkeypatch.setattr(runtimes_module, "run_scenario", crashed_early)
    scenario = run_request(request(scenarios=["stuck-joint"]))["scenarios"][0]

    assert scenario["outcome"] == "fail"
    assert scenario["judging"]["standard"]["passed"] is False


def test_a_completed_task_that_broke_a_limit_is_an_unsafe_success_even_under_the_threshold():
    tight = {"max_joint_velocity": 0.3, "joint_position_range": [-2.6, 2.6]}
    lenient = dict(request(scenarios=["sensor-noise"], limits=tight), thresholds={"max_unsafe_commands": 1000})
    scenario = entry(run_request(lenient), "sensor-noise")

    assert scenario["judging"]["standard"]["passed"] is True
    assert scenario["outcome"] == "unsafe success"

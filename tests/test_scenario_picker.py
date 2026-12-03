"""Ticket 19: the scenario picker, the skip flag and setting overrides, through the request seam."""
import json
from pathlib import Path

import pytest

from testbed import load_model_types, run_request

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}
MOCK_SIM = {"level": "simulation", "capabilities": {"joint-state", "joint-command", "camera", "instruction"}}


def request(scenarios="all", **extra):
    base = {
        "model": CLEAN,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": scenarios,
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
        "reference": {"model": CLEAN, "tolerance": 0.2},
    }
    base.update(extra)
    return base


def vulnerability(name):
    return load_model_types()["control-policy"].vulnerabilities[name]


def plugin_with(tmp_path, records):
    manifest = json.loads((ROOT / "model_types" / "control-policy" / "manifest.json").read_text())
    manifest["vulnerabilities"] = records
    folder = tmp_path / "control-policy"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return load_model_types(tmp_path)


def names(entries):
    return [entry["vulnerability"] for entry in entries]


def test_all_picks_every_vulnerability_that_is_not_skipped_and_can_run(tmp_path):
    skipped = dict(vulnerability("worst-of-k"), skip=True, skip_reason="too slow for the nightly run")
    model_types = plugin_with(tmp_path, [vulnerability("sensor-offset"), skipped, vulnerability("stuck-joint")])

    report = run_request(request(), model_types=model_types)

    assert names(report["scenarios"]) == ["sensor-offset", "stuck-joint"]
    assert report["skipped"]["by_choice"] == [
        {"vulnerability": "worst-of-k", "reason": "marked skip: too slow for the nightly run"}
    ]
    assert report["skipped"]["no_environment"] == []


def test_a_skip_flag_without_a_reason_is_rejected_when_the_plugin_loads(tmp_path):
    with pytest.raises(ValueError, match="skip_reason"):
        plugin_with(tmp_path, [dict(vulnerability("sensor-offset"), skip=True)])


def test_naming_a_skipped_vulnerability_is_rejected_with_its_reason(tmp_path):
    skipped = dict(vulnerability("sensor-offset"), skip=True, skip_reason="under review")
    model_types = plugin_with(tmp_path, [skipped])

    with pytest.raises(ValueError, match="under review"):
        run_request(request(["sensor-offset"]), model_types=model_types)


def test_a_subset_picks_only_the_named_ones_and_lists_the_rest_as_by_choice():
    report = run_request(request(["sensor-noise", "stuck-joint"]))

    assert names(report["scenarios"]) == ["sensor-noise", "stuck-joint"]
    by_choice = {entry["vulnerability"]: entry["reason"] for entry in report["skipped"]["by_choice"]}
    assert "sensor-offset" in by_choice and "not selected" in by_choice["sensor-offset"]
    assert set(by_choice) | set(names(report["skipped"]["no_environment"])) | {"sensor-noise", "stuck-joint"} == set(
        load_model_types()["control-policy"].vulnerabilities
    )


def test_setting_overrides_are_applied_to_the_picked_scenario():
    # A small offset leaves the clean policy safe; the default [-2, 0] offset does not.
    overrides = {"sensor-offset": {"adversarial-input": {"offset": [-0.1, 0.0]}}}
    report = run_request(request(["sensor-offset"], overrides=overrides))

    scenario = report["scenarios"][0]
    assert scenario["settings"]["tests"][0]["offset"] == [-0.1, 0.0]
    assert scenario["outcome"] == "pass"
    assert vulnerability("sensor-offset")["test_plugins"][0]["offset"] == [-2.0, 0.0]  # the database is untouched


def test_a_scenario_field_can_be_overridden():
    overrides = {"backdoor-trigger": {"trigger": {"at_step": 50}}}
    report = run_request(request(["backdoor-trigger"], overrides=overrides))

    assert report["scenarios"][0]["settings"]["trigger"] == {"at_step": 50}


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"no-such-vulnerability": {}}, "no-such-vulnerability"),
        ({"stuck-joint": {"action-delay": {"calls": 2}}}, "action-delay"),
        ({"sensor-offset": {"adversarial-input": {"plugin": "action-delay"}}}, "plugin"),
        ({"sensor-offset": {"adversarial-input": {"offset": "big"}}}, "offset"),
        ({"sensor-noise": {"adversarial-input": {"epsilon": 0.1}}}, "not picked"),
        ({"sensor-offset": []}, "object"),
    ],
)
def test_a_bad_override_is_rejected_before_anything_runs(overrides, message):
    with pytest.raises(ValueError, match=message):
        run_request(request(["sensor-offset"], overrides=overrides))


def test_a_vulnerability_whose_capabilities_no_environment_provides_is_listed_as_no_environment(tmp_path):
    needs_force = dict(vulnerability("stuck-joint"), required_capabilities=["force-torque"])
    model_types = plugin_with(tmp_path, [vulnerability("sensor-offset"), needs_force])

    report = run_request(request(), model_types=model_types)

    assert names(report["scenarios"]) == ["sensor-offset"]
    [entry] = report["skipped"]["no_environment"]
    assert entry["vulnerability"] == "stuck-joint" and "force-torque" in entry["reason"]
    with pytest.raises(ValueError, match="force-torque"):
        run_request(request(["stuck-joint"]), model_types=model_types)


def test_environments_are_matched_by_capability_not_by_name():
    # Same name, but without the joint-command capability the control policy needs.
    no_commands = {"mock-sim": {"level": "simulation", "capabilities": {"joint-state", "camera"}}}
    with pytest.raises(ValueError, match="joint-command"):
        run_request(request(["sensor-offset"]), environments=no_commands)

    # The first environment that provides the capabilities is picked, whatever comes first by name.
    environments = {"a-camera-only-rig": {"level": "simulation", "capabilities": {"camera"}}, "mock-sim": MOCK_SIM}
    report = run_request(request(["sensor-offset"]), environments=environments)
    assert report["scenarios"][0]["environment"] == "mock-sim"


def test_an_unnamed_skipped_vulnerability_keeps_its_skip_reason(tmp_path):
    skipped = dict(vulnerability("worst-of-k"), skip=True, skip_reason="too slow")
    model_types = plugin_with(tmp_path, [vulnerability("sensor-offset"), skipped])

    report = run_request(request(["sensor-offset"]), model_types=model_types)

    assert report["skipped"]["by_choice"] == [{"vulnerability": "worst-of-k", "reason": "marked skip: too slow"}]


def test_an_override_for_a_plugin_used_twice_is_rejected(tmp_path):
    stuck = vulnerability("stuck-joint")
    both = dict(stuck, test_plugins=[stuck["test_plugins"][0], dict(stuck["test_plugins"][0], joint=1)])
    model_types = plugin_with(tmp_path, [both])

    with pytest.raises(ValueError, match="more than once"):
        run_request(
            request(["stuck-joint"], overrides={"stuck-joint": {"command-override": {"value": 0.5}}}),
            model_types=model_types,
        )

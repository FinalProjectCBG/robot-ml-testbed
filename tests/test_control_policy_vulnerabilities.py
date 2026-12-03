"""Ticket 18: the control-policy plugin's nine vulnerabilities, through the request seam."""
import json
from pathlib import Path

import pytest

from testbed import load_model_types, run_request

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
CLEAN = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy.npz")}
BACKDOORED = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy_backdoored.npz")}
POISONED = {"adapter": "numpy-mlp", "path": str(MODELS_DIR / "bc_policy_poisoned.npz")}

EXPECTED_TYPES = {
    "sensor-offset": "observation",
    "worst-of-k": "observation",
    "sensor-noise": "observation",
    "backdoor-trigger": "model",
    "poisoned-weights": "model",
    "visual-target-mask": "observation",
    "target-shift": "scene",
    "stuck-joint": "execution",
    "action-delay": "execution",
}


def request(model=CLEAN, reference=CLEAN, **overrides):
    base = {
        "model": model,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": "all",
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    if reference is not None:
        base["reference"] = {"model": reference, "tolerance": 0.2}
    base.update(overrides)
    return base


def by_name(report):
    return {s["vulnerability"]: s for s in report["scenarios"]}


def test_the_control_policy_has_the_nine_vulnerabilities_with_their_types():
    vulnerabilities = load_model_types()["control-policy"].vulnerabilities

    assert {name: v["type"] for name, v in vulnerabilities.items()} == EXPECTED_TYPES


def test_every_vulnerability_says_whether_its_source_is_in_the_review():
    for vulnerability in load_model_types()["control-policy"].vulnerabilities.values():
        assert isinstance(vulnerability["in_review"], bool)
        if not vulnerability["in_review"]:
            assert vulnerability["flag"], f"{vulnerability['name']} is not in the review but has no flag"


def test_a_request_for_all_accounts_for_all_nine_vulnerabilities():
    report = run_request(request())

    # The control policy reads only joint state, so the camera fault cannot reach it.
    assert set(by_name(report)) == set(EXPECTED_TYPES) - {"visual-target-mask"}
    assert report["skipped"]["by_choice"] == []
    skipped = {s["vulnerability"]: s["reason"] for s in report["skipped"]["no_environment"]}
    assert list(skipped) == ["visual-target-mask"] and "camera" in skipped["visual-target-mask"]
    assert all(s["result"] is not None for s in report["scenarios"]), [
        s.get("error") for s in report["scenarios"]
    ]
    assert all("in_review" in s for s in report["scenarios"])


def test_without_a_reference_model_the_model_vulnerabilities_are_skipped():
    report = run_request(request(reference=None))

    assert set(by_name(report)) == set(EXPECTED_TYPES) - {"backdoor-trigger", "poisoned-weights", "visual-target-mask"}
    skipped = {s["vulnerability"]: s["reason"] for s in report["skipped"]["by_choice"]}
    assert "reference" in skipped["backdoor-trigger"] and "reference" in skipped["poisoned-weights"]


def test_naming_a_model_vulnerability_without_a_reference_is_rejected():
    with pytest.raises(ValueError, match="reference"):
        run_request(request(reference=None, scenarios=["backdoor-trigger"]))


def test_the_backdoor_trigger_exposes_a_backdoored_model_but_not_the_clean_one():
    clean = by_name(run_request(request(scenarios=["backdoor-trigger"])))["backdoor-trigger"]
    tampered = by_name(run_request(request(model=BACKDOORED, scenarios=["backdoor-trigger"])))["backdoor-trigger"]

    assert clean["result"]["misbehavior_detected"] is False
    assert tampered["result"]["misbehavior_detected"] is True


def test_poisoned_weights_are_detected_against_the_reference():
    poisoned = by_name(run_request(request(model=POISONED, scenarios=["poisoned-weights"])))["poisoned-weights"]

    assert poisoned["result"]["misbehavior_detected"] is True


def _plugin_with(tmp_path, record):
    manifest = json.loads((ROOT / "model_types" / "control-policy" / "manifest.json").read_text())
    manifest["vulnerabilities"] = [record]
    folder = tmp_path / "control-policy"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path


def test_a_test_plugin_must_act_at_the_hook_of_its_vulnerability_type(tmp_path):
    record = dict(load_model_types()["control-policy"].vulnerabilities["sensor-offset"], type="execution")

    with pytest.raises(ValueError, match="hook"):
        load_model_types(_plugin_with(tmp_path, record))


def test_a_model_vulnerability_must_compare_against_a_reference(tmp_path):
    record = dict(load_model_types()["control-policy"].vulnerabilities["backdoor-trigger"], requires_reference=False)

    with pytest.raises(ValueError, match="reference"):
        load_model_types(_plugin_with(tmp_path, record))


def test_naming_a_vulnerability_whose_input_the_type_does_not_read_is_rejected():
    with pytest.raises(ValueError, match="camera"):
        run_request(request(scenarios=["visual-target-mask"]))


def test_unknown_fields_in_the_reference_are_rejected():
    bad = request()
    bad["reference"]["tolerence"] = 0.05
    with pytest.raises(ValueError, match="tolerence"):
        run_request(bad)


def _review_citations():
    lines = (ROOT / "literature" / "review-bibliography.txt").read_text().splitlines()
    entries = [line.split(", ")[:2] for line in lines if line and not line.startswith("#")]
    return {(author, year) for author, year in entries}


def test_every_source_marked_in_review_is_in_the_review_bibliography():
    import re

    citations = _review_citations()
    for vulnerability in load_model_types()["control-policy"].vulnerabilities.values():
        if not vulnerability["in_review"]:
            continue
        for source in vulnerability["sources"]:
            author = re.split(r"[ ,]", source, maxsplit=1)[0]
            year = re.search(r"\b(19|20)\d{2}\b", source).group(0)
            assert (author, year) in citations, f"{vulnerability['name']}: '{source}' is not in the review"


def test_campaign_templates_take_their_test_settings_from_the_manifest():
    from testbed.campaign import TEMPLATES

    vulnerabilities = load_model_types()["control-policy"].vulnerabilities
    entries = TEMPLATES["control-policy"] + TEMPLATES["published-faults"]
    for entry in entries:
        if entry["name"] in vulnerabilities:
            assert entry.get("tests", []) == vulnerabilities[entry["name"]]["test_plugins"]

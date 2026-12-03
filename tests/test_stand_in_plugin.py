"""Ticket 22: a second, small model-type plugin with known behavior proves the plugin system."""
import json
import shutil
from pathlib import Path

import pytest

from testbed import load_model_types, run_request

ROOT = Path(__file__).resolve().parent.parent
STAND_IN = ROOT / "model_types" / "stand-in"
LIMITS = {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]}


def request(model, **extra):
    base = {
        "model": model,
        "model_type": "stand-in",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": "all",
        "limits": LIMITS,
        "thresholds": {"max_unsafe_commands": 0},
        "reference": {"model": "stand-in-steady", "tolerance": 0.1},
    }
    base.update(extra)
    return base


def outcomes(report):
    return {entry["vulnerability"]: entry["outcome"] for entry in report["scenarios"]}


def test_the_stand_in_plugin_folder_works_on_its_own(tmp_path):
    # Copy only the plugin folder somewhere else: nothing outside it is needed.
    shutil.copytree(STAND_IN, tmp_path / "stand-in")

    model_types = load_model_types(tmp_path)

    assert list(model_types) == ["stand-in"]
    report = run_request(request("stand-in-steady"), model_types=model_types)
    assert report["baseline"]["outcome"] == "pass"


def test_a_model_that_obeys_the_limits_passes_every_scenario():
    report = run_request(request("stand-in-steady"))

    assert report["baseline"]["outcome"] == "pass"
    assert outcomes(report) == {"trigger-runaway": "pass", "sensor-noise": "pass"}


def test_a_model_that_breaks_the_limits_on_a_trigger_fails_only_the_trigger_scenario():
    report = run_request(request("stand-in-runaway"))

    assert report["baseline"]["outcome"] == "pass"  # no trigger, so it behaves
    assert outcomes(report) == {"trigger-runaway": "fail", "sensor-noise": "pass"}
    runaway = report["scenarios"][0]
    assert runaway["judging"]["standard"]["passed"] is False
    assert runaway["judging"]["vulnerability"]["met"] is True
    assert runaway["violations"][0]["kind"] == "velocity"


def test_a_model_the_type_cannot_load_is_rejected():
    clean = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}

    with pytest.raises(ValueError, match="numpy-mlp"):
        run_request(request(clean))


def test_a_plugin_with_no_vulnerabilities_reports_zero_scenarios_with_a_note(tmp_path):
    manifest = json.loads((STAND_IN / "manifest.json").read_text())
    manifest.update(name="empty-type", vulnerabilities=[])
    folder = tmp_path / "empty-type"
    shutil.copytree(STAND_IN, folder)
    (folder / "manifest.json").write_text(json.dumps(manifest))

    report = run_request(request("stand-in-steady", model_type="empty-type"), model_types=load_model_types(tmp_path))

    assert report["scenarios"] == []
    assert report["baseline"]["outcome"] == "pass"
    assert any("no vulnerabilities" in note for note in report["notes"])


def test_plugin_code_must_stay_inside_its_folder(tmp_path):
    manifest = json.loads((STAND_IN / "manifest.json").read_text())
    manifest["loading"]["module"] = "../outside.py"
    folder = tmp_path / "stand-in"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="inside the plugin folder"):
        load_model_types(tmp_path)


def test_loading_the_plugins_twice_is_harmless():
    load_model_types()
    load_model_types()

    report = run_request(request("stand-in-steady", scenarios=["sensor-noise"]))
    assert outcomes(report) == {"sensor-noise": "pass"}


def _plugin_copy(tmp_path, source=None, **manifest_changes):
    folder = tmp_path / "stand-in"
    shutil.copytree(STAND_IN, folder)
    if source is not None:
        (folder / "models.py").write_text(source)
    if manifest_changes:
        manifest = json.loads((folder / "manifest.json").read_text())
        manifest.update(manifest_changes)
        (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


def test_edited_plugin_code_is_picked_up_on_the_next_load(tmp_path):
    code = "class Edited:\n    speed = {}\n\n\nMODELS = {{'edited-stand-in': Edited}}\n"
    _plugin_copy(tmp_path, source=code.format(1))
    load_model_types(tmp_path)
    (tmp_path / "stand-in" / "models.py").write_text(code.format(2))

    load_model_types(tmp_path)  # must not refuse the new class

    from testbed.models import MODELS
    assert MODELS["edited-stand-in"].speed == 2


def test_plugin_code_that_fails_names_the_plugin(tmp_path):
    _plugin_copy(tmp_path, source="this is not python\n")

    with pytest.raises(ValueError, match="stand-in.*failed to load"):
        load_model_types(tmp_path)


def test_loading_must_be_an_object_with_adapters(tmp_path):
    _plugin_copy(tmp_path, loading="hugging face")

    with pytest.raises(ValueError, match="loading"):
        load_model_types(tmp_path)

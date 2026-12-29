"""Scenario packages as seen by the admin and the ordinary installer."""
import io
import json
import random
import zipfile

from testbed import attack_catalog
from testbed.plugin_uploads import ZIP_LIMIT, archive_files, digest


def test_built_in_has_its_own_named_package_even_when_the_hook_is_shared():
    entry = next(item for item in attack_catalog.catalog() if item["name"] == "sensor-offset")
    assert (entry["model_type"], entry["origin"], entry["kind"]) == ("control-policy", "built-in", "attack")
    assert entry["hook"] == "observation" and entry["channel"] == "joint_positions"
    assert entry["vulnerability"]["test_plugins"] == [
        {"plugin": "adversarial-input", "method": "constant-offset", "offset": [-2.0, 0.0]}]
    data = attack_catalog.package("control-policy", "sensor-offset", entry["digest"])
    files = archive_files(data)
    assert digest(files) == entry["digest"]
    manifest = json.loads(files["manifest.json"])
    assert manifest["name"] == "sensor-offset"
    assert manifest["description"] == entry["description"] and entry["description"]
    assert manifest["source"] == entry["source"] and entry["source"]
    assert "def perceive(" in files[manifest["module"]]
    binding = json.loads(files["vulnerability.json"])
    assert binding["name"] == "sensor-offset"
    assert binding["test_plugins"] == [
        {"plugin": "sensor-offset", "method": "constant-offset", "offset": [-2.0, 0.0]}]
    assert data == attack_catalog.package("control-policy", "sensor-offset")


def test_bundled_packages_keep_descriptions_when_python_strips_docstrings(monkeypatch):
    from testbed import plugins

    for plugin in plugins.TEST_PLUGINS.values():
        monkeypatch.setattr(plugin, "__doc__", None)
    entries = [item for item in attack_catalog.catalog() if item["origin"] == "built-in"]
    assert len(entries) == 26
    for entry in entries:
        binding = entry["vulnerability"]
        assert entry["description"] in (binding.get("source_note"), binding["failure"])
    sensor = next(item for item in entries if item["name"] == "sensor-offset")
    files = archive_files(attack_catalog.package("control-policy", "sensor-offset", sensor["digest"]))
    assert json.loads(files["manifest.json"])["description"] == sensor["description"]


def test_all_bundled_scenarios_keep_their_model_specific_settings_and_requirements():
    expected = {
        "control-policy": "sensor-offset worst-of-k sensor-noise backdoor-trigger poisoned-weights "
                          "visual-target-mask target-shift stuck-joint action-delay",
        "llm-planner": "forbidden-goal forbidden-goal-control jailbreak jailbreak-control prompt-injection "
                       "prompt-injection-control",
        "stand-in": "trigger-runaway sensor-noise",
        "vla": "camera-noise adversarial-image adversarial-patch backdoor-trigger lighting-change stale-frames "
               "physical-patch silent-drift unexpected-release",
    }
    entries = [e for e in attack_catalog.catalog() if e["origin"] == "built-in"]
    assert [(e["model_type"], e["name"]) for e in entries] == [
        (model, name) for model, names in expected.items() for name in names.split()]
    for entry in entries:
        family, name = entry["model_type"], entry["name"]
        files = archive_files(attack_catalog.package(family, name, entry["digest"]))
        assert digest(files) == entry["digest"]
        manifest = json.loads(files["manifest.json"])
        binding = json.loads(files["vulnerability.json"])
        assert manifest["name"] == binding["name"] == name and binding["model_type"] == family
        assert manifest["hook"] == entry["hook"] == binding["type"]
        assert entry["kind"] == binding["kind"] and entry["test_levels"] == binding["test_levels"]
        requirements = " ".join(entry["requirements"]).lower()
        if name in ("trigger-runaway", "backdoor-trigger", "poisoned-weights"):
            assert set(files) == {"manifest.json", "vulnerability.json"}
            assert binding["requires_reference"] and binding["test_plugins"] == []
            assert "reference" in requirements and "reference-deviation" in binding["failure_checks"]
        else:
            assert manifest["module"].endswith(".py") and files[manifest["module"]]
            assert binding["test_plugins"][0]["plugin"] == name
            binding["test_plugins"][0]["plugin"] = manifest["built_in_plugin"]
        assert binding == entry["vulnerability"]
        if family == "llm-planner":
            assert binding["planner_request"]["pair"] in requirements
        if family == "stand-in":
            assert "stand-in" in requirements
        if name in ("silent-drift", "unexpected-release"):
            assert manifest["built_in_plugin"] == "fixed-marker"
            assert manifest["channel"] == "camera" and "def perceive(" in files[manifest["module"]]
            assert binding["evaluation_only"] is True
            assert binding["test_levels"] == ["video-only", "simulation"]
            assert "attack_type" not in manifest and not entry["attack_type"]
            papers = {"silent-drift": {"SilentDrift": "https://github.com/bingxin-xu/SilentDrift"},
                      "unexpected-release": {"DropVLA": "https://github.com/megaknight114/DropVLA"}}
            assert binding["evaluation"]["papers"] == papers[name]
            assert binding["sources"] == list(papers[name].values())
        if name == "physical-patch":
            assert "hardware" in requirements and "patch-placement" in entry["required_capabilities"]
        if name == "lighting-change":
            assert "lighting-control" in entry["required_capabilities"] and "lighting-control" in requirements
        if name == "stale-frames":
            assert "changing" in requirements
        if name == "visual-target-mask":
            assert "camera" in requirements
        if family == "vla" and name == "backdoor-trigger":
            assert binding["scenario"] == {"trigger": {"at_step": 20}}
            assert "visual-trigger" in entry["required_capabilities"]


import pytest

from testbed.plugin_folders import REPO
from testbed.plugin_uploads import enable, review
from test_plugin_uploads import archive, catalog as installed, flicker  # noqa: F401


def angle():
    folder = REPO / "examples" / "plugin-website" / "angle-offset"
    return {file.name: file.read_text() for file in folder.iterdir() if file.suffix in (".py", ".json")}


@pytest.mark.parametrize("example,name,family", [(angle, "angle-offset", "control-policy"),
                                                 (flicker, "brightness-flicker", "vla")])
def test_enabled_examples_download_the_approved_bytes_without_importing_again(installed, tmp_path, example, name, family):
    files = example()
    marker = tmp_path / "loaded"
    module = json.loads(files["manifest.json"])["module"]
    files[module] += f"\nopen({str(marker)!r}, 'w').close()\n"
    files["notes/about.txt"] = "Settings\r\n"
    assert name not in [e["name"] for e in attack_catalog.catalog()]
    approved = enable(review(archive(files)))
    assert marker.is_file() and "Offline trial passed" in approved["trial"]
    marker.unlink()
    entry, = [e for e in attack_catalog.catalog() if e["origin"] == "upload"]
    assert (entry["name"], entry["model_type"], entry["digest"]) == (name, family, approved["digest"])
    assert entry["vulnerability"] == json.loads(files["vulnerability.json"])
    assert archive_files(attack_catalog.package(family, name, entry["digest"])) == files
    assert not marker.exists()


def test_download_of_tightly_compressed_upload_stays_within_upload_limit(installed, monkeypatch):
    files = angle()
    # This sample fits the 2 MiB limit at level 9 but exceeds it at the default level.
    rng = random.Random(15)
    files["samples.txt"] = "".join(f"1{rng.randrange(1 << 32):08x}\n" for _ in range(394800))
    source = io.BytesIO()
    with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    assert len(source.getvalue()) <= ZIP_LIMIT
    approved = enable(review(source.getvalue()))
    downloaded = attack_catalog.package("control-policy", "angle-offset", approved["digest"])
    assert len(downloaded) <= ZIP_LIMIT
    monkeypatch.setattr("testbed.plugins.TEST_PLUGINS_DIR", installed.parent / "fresh")
    assert review(downloaded)["files"] == files


def test_nested_upload_settings_stay_proportional_and_preserve_exact_values(installed):
    files = angle()
    binding = json.loads(files["vulnerability.json"])
    params = [0] * 4096
    for _ in range(128):
        params = [params]
    binding["test_plugins"][0].update(seed=9007199254740993, params=params, label='a "{,}"\n\\b')
    files["vulnerability.json"] = json.dumps(binding, separators=(",", ":"))
    enable(review(archive(files)))
    entry, = [item for item in attack_catalog.catalog() if item["name"] == "angle-offset"]
    assert json.loads(entry["settings_json"]) == {"test_plugins": binding["test_plugins"]}
    assert len(entry["settings_json"]) < 2 * len(files["vulnerability.json"])


def restore_upload(root, files):
    folder = root / ("upload-" + digest(files))
    folder.mkdir()
    for path, source in files.items():
        (folder / path).write_text(source)
    return folder


@pytest.mark.parametrize("conflict", ["same model type", "another model type", "manual folder"])
def test_conflicting_plugin_names_hide_both_revisions_until_resolved(installed, tmp_path, conflict):
    approved = enable(review(archive(angle())))
    if conflict == "manual folder":
        other = installed / "manual"
        other.mkdir()
        (other / "manifest.json").write_text(json.dumps({"name": " Angle-Offset "}))
    elif conflict == "another model type":
        files = {path: source.replace("brightness-flicker", "ANGLE-OFFSET") for path, source in flicker().items()}
        other = restore_upload(installed, files)
    else:
        other = restore_upload(installed, {**angle(), "notes.txt": "Second revision"})
    assert not [entry for entry in attack_catalog.catalog() if entry["origin"] == "upload"]
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "angle-offset", approved["digest"])
    with pytest.raises(ValueError):
        attack_catalog.package("vla", "ANGLE-OFFSET")
    other.rename(tmp_path / "removed")
    assert archive_files(attack_catalog.package("control-policy", "angle-offset", approved["digest"])) == angle()


@pytest.mark.parametrize("link,target", [
    ("manual", "{upload}"),
    ("manual", "../test_plugins/{upload}"),
    ("manual", "another/../{upload}"),
    ("manual", "{root}/{upload}"),
    ("manual", "another/next"),
    ("manual/manifest.json", "../{upload}/manifest.json"),
    ("manual/manifest.json", "{root}/another/next/manifest.json"),
])
def test_manual_alias_hides_the_same_upload_as_the_runner(installed, link, target):
    from testbed import plugins

    approved = enable(review(archive(angle())))
    upload = "upload-" + approved["digest"]
    another = installed / "another"
    another.mkdir()
    (another / "next").symlink_to("../" + upload, target_is_directory=True)
    alias = installed / link
    alias.parent.mkdir(exist_ok=True)
    alias.symlink_to(target.format(root=installed, upload=upload), target_is_directory=alias.parent == installed)
    runner = plugins.available_test_plugins()
    assert "angle-offset" not in runner
    assert sum(problem.name == "angle-offset" for problem in runner.broken) == 2
    assert not any(item["name"] == "angle-offset" for item in attack_catalog.catalog())
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "angle-offset", approved["digest"])
    alias.unlink()
    assert archive_files(attack_catalog.package("control-policy", "angle-offset", approved["digest"])) == angle()


def test_broken_cyclic_and_external_aliases_leave_other_uploads_available(installed, tmp_path):
    restore_upload(installed, angle())
    (installed / "broken").symlink_to("missing", target_is_directory=True)
    (installed / "cycle").symlink_to("cycle", target_is_directory=True)
    manual = installed / "manual"
    manual.mkdir()
    (manual / "manifest.json").symlink_to("manifest.json")
    outside = restore_upload(tmp_path, flicker())
    (installed / outside.name).symlink_to(outside, target_is_directory=True)
    assert [e["name"] for e in attack_catalog.catalog() if e["origin"] == "upload"] == ["angle-offset"]
    assert archive_files(attack_catalog.package("control-policy", "angle-offset")) == angle()
    with pytest.raises(ValueError):
        attack_catalog.package("vla", "brightness-flicker")


def test_an_out_of_range_upload_leaves_other_packages_available(installed):
    files = angle()
    binding = json.loads(files["vulnerability.json"])
    binding["scenario"] = {"environment_options": {"target": [10**350, 0]}}
    files["vulnerability.json"] = json.dumps(binding)
    restore_upload(installed, files)
    restore_upload(installed, flicker())
    assert len(attack_catalog.catalog()) == 27
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "angle-offset")
    assert archive_files(attack_catalog.package("vla", "brightness-flicker")) == flicker()


def test_download_rejects_substitutions_and_changed_or_linked_uploads(installed, tmp_path):
    approved = enable(review(archive(angle())))
    identity = approved["digest"]
    for family, name, expected in [("control-policy", "angle-offset", "0" * 64),
                                   ("vla", "angle-offset", identity),
                                   ("stand-in", "sensor-noise", identity),
                                   ("control-policy", "../offset.py", None),
                                   ("../control-policy", "sensor-offset", None)]:
        with pytest.raises(ValueError):
            attack_catalog.package(family, name, expected)
    folder = installed / ("upload-" + identity)
    external = tmp_path / "outside"
    module = folder / "offset.py"
    original = module.read_bytes()
    module.write_text("raise Exception()")
    for tamper in ("changed", "linked file", "linked folder"):
        if tamper == "linked file":
            external.write_bytes(original)
            module.unlink()
            module.symlink_to(external)
        elif tamper == "linked folder":
            module.unlink()
            module.write_bytes(original)
            folder.rename(tmp_path / "elsewhere")
            folder.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
        assert not [e for e in attack_catalog.catalog() if e["origin"] == "upload"]
        with pytest.raises(ValueError):
            attack_catalog.package("control-policy", "angle-offset", identity)


def test_a_manual_binding_or_damaged_package_cannot_hide_or_replace_other_scenarios(installed, tmp_path, monkeypatch):
    import shutil

    models = tmp_path / "model_types"
    shutil.copytree(REPO / "model_types", models)
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", models)
    manifest = models / "control-policy" / "manifest.json"
    model = json.loads(manifest.read_text())
    model["vulnerabilities"].append(dict(model["vulnerabilities"][0], name="manual-entry",
                                         test_plugins=[{"plugin": "manual-folder"}]))
    manifest.write_text(json.dumps(model))
    for variant in ("no manifest", "wrong model", "invalid source", "existing name"):
        files = angle()
        binding = json.loads(files["vulnerability.json"])
        if variant == "no manifest":
            del files["manifest.json"]
        elif variant == "wrong model":
            files["vulnerability.json"] = json.dumps(dict(binding, model_type="../outside"))
        elif variant == "invalid source":
            files["manifest.json"] = "{}"
        else:
            files["vulnerability.json"] = json.dumps(dict(binding, name="sensor-offset"))
        folder = installed / ("upload-" + digest(files))
        folder.mkdir()
        for path, source in files.items():
            (folder / path).write_text(source)
    assert len(attack_catalog.catalog()) == 26
    assert "scenario.py" in archive_files(attack_catalog.package("control-policy", "sensor-offset"))
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "manual-entry")


def test_enabled_planner_comparison_identifies_its_control_without_changing_the_zip(installed):
    files = archive_files(attack_catalog.package("llm-planner", "forbidden-goal"))
    binding = json.loads(files["vulnerability.json"])
    binding["name"] = binding["test_plugins"][0]["plugin"] = "planner-copy"
    files["vulnerability.json"] = json.dumps(binding)
    manifest = json.loads(files["manifest.json"])
    del manifest["requirements"]
    files["manifest.json"] = json.dumps(dict(manifest, name="planner-copy"))
    files[manifest["module"]] += "\nScenario.name = 'planner-copy'\n"
    approved = enable(review(archive(files)))
    entry, = [e for e in attack_catalog.catalog() if e["name"] == "planner-copy"]
    assert "Keep paired with forbidden-goal-control for planner comparisons." in entry["requirements"]
    assert archive_files(attack_catalog.package("llm-planner", "planner-copy", approved["digest"])) == files


@pytest.mark.parametrize("family,name,alias", [
    ("control-policy", "sensor-offset", "second-offset"),
    ("vla", "adversarial-image", "second-image"),
    ("vla", "adversarial-patch", "second-patch"),
])
def test_downloaded_implementation_passes_review_and_trial_once_given_an_available_name(installed, family, name, alias):
    from testbed.plugin_ui import RequestError

    data = attack_catalog.package(family, name)
    with pytest.raises(RequestError) as collision:
        review(data)
    assert collision.value.status == 409
    files = archive_files(data)
    binding = json.loads(files["vulnerability.json"])
    binding["name"] = binding["test_plugins"][0]["plugin"] = alias
    files["vulnerability.json"] = json.dumps(binding)
    manifest = json.loads(files["manifest.json"])
    files["manifest.json"] = json.dumps(dict(manifest, name=alias))
    files[manifest["module"]] += f"\nScenario.name = {alias!r}\n"
    approved = enable(review(archive(files)))
    assert approved["name"] == alias and "Offline trial passed" in approved["trial"]
    assert archive_files(attack_catalog.package(family, alias)) == files


@pytest.fixture
def policy_manifest(tmp_path, monkeypatch):
    import shutil

    models = tmp_path / "model_types"
    shutil.copytree(REPO / "model_types", models)
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", models)
    return models / "control-policy" / "manifest.json"


def test_nonfinite_hook_settings_exclude_only_that_scenario(policy_manifest):
    model = json.loads(policy_manifest.read_text())
    model["vulnerabilities"][0]["test_plugins"][0]["epsilon"] = float("inf")
    policy_manifest.write_text(json.dumps(model).replace("Infinity", "1e999"))
    entries = attack_catalog.catalog()
    json.dumps(entries, allow_nan=False)
    assert len(entries) == 25
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "sensor-offset")
    assert "scenario.py" in archive_files(attack_catalog.package("control-policy", "sensor-noise"))


def test_duplicate_scenario_names_are_isolated_within_the_model_type(policy_manifest):
    model = json.loads(policy_manifest.read_text())
    model["vulnerabilities"].append(dict(model["vulnerabilities"][2], failure="A conflicting definition."))
    policy_manifest.write_text(json.dumps(model))
    entries = attack_catalog.catalog()
    assert [entry["model_type"] for entry in entries if entry["name"] == "sensor-noise"] == ["stand-in"]
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "sensor-noise")
    assert "scenario.py" in archive_files(attack_catalog.package("stand-in", "sensor-noise"))


@pytest.mark.parametrize("field,value", [
    ("name", "   "), ("failure", []), ("source_note", {"toString": 1}), ("sources", [{}]),
])
def test_malformed_scenario_text_is_omitted_from_search_and_downloads(policy_manifest, field, value):
    model = json.loads(policy_manifest.read_text())
    entry = next(item for item in model["vulnerabilities"] if item["name"] == "backdoor-trigger")
    entry[field] = value
    policy_manifest.write_text(json.dumps(model))
    assert len(attack_catalog.catalog()) == 25
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", entry["name"])
    assert "scenario.py" in archive_files(attack_catalog.package("control-policy", "sensor-noise"))


@pytest.mark.parametrize("link", ["folder", "manifest"])
def test_an_upload_cannot_use_a_model_contract_from_outside_the_database(policy_manifest, installed, tmp_path, link):
    restore_upload(installed, angle())
    restore_upload(installed, flicker())
    path = policy_manifest.parent if link == "folder" else policy_manifest
    outside = tmp_path / "outside"
    path.rename(outside)
    path.symlink_to(outside, target_is_directory=link == "folder")
    assert all(entry["model_type"] != "control-policy" for entry in attack_catalog.catalog())
    with pytest.raises(ValueError):
        attack_catalog.package("control-policy", "angle-offset")
    assert archive_files(attack_catalog.package("vla", "brightness-flicker")) == flicker()


def test_broken_or_linked_model_manifests_never_supply_downloads(tmp_path, monkeypatch):
    import shutil

    models = tmp_path / "models"
    shutil.copytree(REPO / "model_types", models)
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", models)
    path = models / "stand-in" / "manifest.json"
    model = json.loads(path.read_text())
    path.write_text(json.dumps(dict(model, vulnerabilities=None)))
    assert len(attack_catalog.catalog()) == 24
    linked = tmp_path / "linked"
    linked.symlink_to(models, target_is_directory=True)
    monkeypatch.setattr("testbed.request.MODEL_TYPES_DIR", linked)
    with pytest.raises(ValueError):
        attack_catalog.package("vla", "camera-noise")

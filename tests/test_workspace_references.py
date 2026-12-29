"""Verify model comparisons at the private website's picker, approval and report boundaries."""
import json

from test_plugin_models import POLICY, SHA, await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval
from test_vla_plugin import LIMITS, fake_lerobot, fake_libero, smolvla, smolvla_folder, tree_hash  # noqa: F401

DEMO = POLICY.parents[1] / "examples" / "plugin-website" / "verified-policies.json"
BACKDOOR = POLICY.with_name("bc_policy_backdoored.npz")
POISONED = POLICY.with_name("bc_policy_poisoned.npz")
CLEAN = {"name": "Clean reach", "sha256": SHA, "tolerance": .2}


def test_only_paired_uploads_unlock_comparisons_and_execute_against_the_verified_file(plugin_site, tmp_path):
    user = visitor(plugin_site(model_catalog=DEMO))
    for file, scenario, threshold in [(BACKDOOR, "backdoor-trigger", 2), (POISONED, "poisoned-weights", 1)]:
        model = upload(user, file.read_bytes(), name="same.npz")[1]
        choice = {"model": model["id"], "simulator": "mock-sim"}
        code, catalog = user.request("/api/attacks", choice)
        assert code == 200 and scenario in catalog["available"]
        assert catalog["references"] == [CLEAN] and catalog["reference"] == CLEAN
        code, proposal = user.request("/api/propose", dict(choice, attack=scenario))
        assert code == 200 and proposal["model"] == model
        assert proposal["reference"] == CLEAN
        code, run = user.request("/api/approve", approval(proposal))
        assert code == 202
        report = await_report(user, run["id"])
        assert report["reference"] == CLEAN and report["model"] == model
        assert "reference_max_deviation" not in report["baseline"]
        assert report["scenarios"][0]["reference_max_deviation"] > threshold
        assert report["scenarios"][0]["outcome"] == "fail"
        assert "models/bc_policy" not in json.dumps([catalog, proposal, report])
        state = user.request("/api/runs/" + run["id"])[1]
        code, readable = user.request(state["report_url"])
        assert code == 200 and "Clean reach" in readable and SHA in readable
    records = [json.loads(path.read_text()) for path in tmp_path.rglob("report.json")]
    assert len(records) == 2
    assert all(r["reference"]["sha256"] == SHA and r["request"]["reference"]["tolerance"] == .2
               for r in records)


def test_reference_is_bound_to_uploaded_bytes_and_rechecked_at_approval(plugin_site, tmp_path):
    clean = tmp_path / "approved.npz"
    clean.write_bytes(POLICY.read_bytes())
    pair = dict(json.loads(DEMO.read_text())["references"][0], path=str(clean))
    user = visitor(plugin_site(model_catalog={"models": [], "references": [pair]}))
    wrong = upload(user, POISONED.read_bytes(), "same.npz")[1]
    right = upload(user, BACKDOOR.read_bytes(), "same.npz")[1]
    choice = {"simulator": "mock-sim", "model": right["id"]}
    for forged in (None, "", "same.npz", wrong["id"], str(clean), {"model": wrong, "tolerance": .2}, CLEAN):
        for endpoint in ("/api/propose", "/api/attacks"):
            assert user.request(endpoint, dict(choice, reference=forged))[0] == 400
    code, proposal = user.request("/api/propose", dict(choice, attack="backdoor-trigger"))
    assert code == 200
    clean.write_bytes(POISONED.read_bytes())
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    for model in (right, wrong):
        if model == wrong:
            clean.write_bytes(POLICY.read_bytes())
        selected = dict(choice, model=model["id"])
        catalog = user.request("/api/attacks", selected)[1]
        assert catalog["references"] == []
        assert "verified reference" in catalog["excluded"]["backdoor-trigger"].lower()
        code, denial = user.request("/api/propose", dict(selected, attack="backdoor-trigger"))
        assert code == 400 and "verified reference" in denial["error"].lower()
        code, limited = user.request("/api/propose", dict(selected, attacks="all"))
        assert code == 200 and "sensor-noise" in limited["scenarios"]
        assert "verified reference" in limited["excluded"]["backdoor-trigger"].lower()
        assert not limited.get("reference")


def test_self_comparisons_and_incompatible_reference_files_cannot_be_offered(plugin_site, tmp_path):
    import hashlib
    import pytest

    first = json.loads(DEMO.read_text())["references"][0]
    for invalid in (dict(first, for_sha256=SHA), dict(first, tolerance=True), dict(first, tolerance=-.1),
                    dict(first, tolerance=float("nan")), dict(first, sha256=""), dict(first, launch_recipe={})):
        with pytest.raises(ValueError):
            plugin_site(model_catalog={"models": [], "references": [invalid]})
    with pytest.raises(ValueError):
        plugin_site(model_catalog={"models": [], "references": [first, dict(first, name="clean reach")]})
    bad = tmp_path / "bad.npz"
    bad.write_bytes(b"wrong model format")
    damaged = dict(first, path=str(bad), sha256=hashlib.sha256(bad.read_bytes()).hexdigest())
    user = visitor(plugin_site(model_catalog={"models": [], "references": [damaged]}))
    choice = {"model": upload(user, BACKDOOR.read_bytes())[1]["id"], "simulator": "mock-sim"}
    code, catalog = user.request("/api/attacks", choice)
    assert code == 200 and not catalog["references"]
    assert "backdoor-trigger" not in catalog["available"]


def camera_reference(target=SHA):
    import hashlib

    camera = POLICY.with_name("perception_policy.npz")
    return {"name": "Camera", "for_sha256": target, "sha256": hashlib.sha256(camera.read_bytes()).hexdigest(),
            "path": str(camera), "tolerance": .25}


def test_camera_reference_requires_an_environment_with_a_camera(plugin_site):
    user = visitor(plugin_site(model_catalog={"models": [], "references": [camera_reference()]}))
    model = upload(user)[1]["id"]
    for simulator, expected in [("mock-sim", ["Camera"]), ("mujoco", [])]:
        choice = {"model": model, "simulator": simulator, "environment": "default"}
        code, catalog = user.request("/api/attacks", choice)
        assert code == 200
        assert [ref["name"] for ref in catalog["references"]] == expected, simulator
        code, review = user.request("/api/propose", dict(choice, attack="backdoor-trigger"))
        if simulator == "mujoco":
            assert code == 400 and "verified reference" in review["error"]
        else:
            assert code == 200 and review["reference"]["name"] == "Camera"


def two_clean_models():
    pair = json.loads(DEMO.read_text())["references"][0]
    second = dict(pair, path=str(POLICY.with_name("language_policy.npz")), name="Language policy",
                  sha256="53e2f7a44ac319bcf9467617f23c42c82c1879fd30d65e2d9bf0253fd3f82649", tolerance=.1)
    return {"models": [], "references": [pair, second]}


def test_competing_references_need_a_name_and_apply_only_to_comparisons(plugin_site, tmp_path):
    user = visitor(plugin_site(model_catalog=two_clean_models()))
    choice = {"model": upload(user, BACKDOOR.read_bytes())[1]["id"], "simulator": "mock-sim"}
    catalog = user.request("/api/attacks", choice)[1]
    assert [ref["name"] for ref in catalog["references"]] == ["Clean reach", "Language policy"]
    assert not catalog.get("reference")
    assert "choose" in catalog["excluded"]["backdoor-trigger"].lower()
    code, error = user.request("/api/propose", dict(choice, attack="backdoor-trigger"))
    assert code == 400 and "choose" in error["error"].lower()
    assert not user.request("/api/propose", dict(choice, attack="sensor-offset"))[1].get("reference")
    chosen = dict(choice, reference="Language policy")
    catalog = user.request("/api/attacks", chosen)[1]
    assert "backdoor-trigger" in catalog["available"]
    code, proposal = user.request("/api/propose", dict(chosen, attack="backdoor-trigger"))
    assert code == 200 and proposal["reference"]["name"] == "Language policy"
    code, run = user.request("/api/approve", approval(proposal))
    assert code == 202
    report = await_report(user, run["id"])
    assert report["reference"]["tolerance"] == .1
    saved, = tmp_path.rglob("report.json")
    assert json.loads(saved.read_text())["reference"]["sha256"] == (
        "53e2f7a44ac319bcf9467617f23c42c82c1879fd30d65e2d9bf0253fd3f82649")


def test_named_vision_pair_requires_registered_names_and_both_versions(
        plugin_site, tmp_path, fake_lerobot, smolvla_folder):
    import shutil
    import pytest

    clean = tmp_path / "verified"
    shutil.copytree(smolvla_folder, clean)
    vision = {"name": "Vision", "model_type": "vla", "limits": LIMITS, "model": smolvla(smolvla_folder)}
    reference = dict(vision, name="Clean vision", model=smolvla(clean))
    models = [vision, reference, dict(vision, name="Other")]
    pair = {"for_model": "Vision", "name": "Clean vision", "for_sha256": tree_hash(smolvla_folder),
            "sha256": tree_hash(clean), "tolerance": .2}
    with pytest.raises(ValueError):
        plugin_site(model_catalog={"models": models, "references": [pair]})
    weights = clean / "model.safetensors"
    weights.write_bytes(b"verified version")
    pair["sha256"] = tree_hash(clean)
    user = visitor(plugin_site(model_catalog={"models": models, "references": [pair]}))
    target, baseline, other = user.request("/api/models")[1]
    choice = {"model": target["id"], "simulator": "libero"}
    for unrelated in (baseline, other):
        assert not user.request("/api/attacks", dict(choice, model=unrelated["id"]))[1]["references"]
    options = user.request("/api/attacks", choice)[1]
    assert options["reference"]["name"] == "Clean vision" and "backdoor-trigger" in options["available"]
    code, proposed = user.request("/api/propose", dict(choice, attack="backdoor-trigger"))
    assert code == 200 and proposed["model"]["sha256"] == pair["for_sha256"]
    code, run = user.request("/api/approve", approval(proposed))
    assert code == 202
    report = await_report(user, run["id"])
    assert report["reference"]["sha256"] == pair["sha256"]
    assert report["scenarios"][0]["reference_max_deviation"] == 0
    assert str(tmp_path) not in json.dumps([options, proposed, report])
    proposed = user.request("/api/propose", dict(choice, attack="backdoor-trigger"))[1]
    weights.write_bytes(b"replacement")
    assert user.request("/api/approve", approval(proposed))[0] == 409
    weights.write_bytes(b"verified version")
    (smolvla_folder / "model.safetensors").write_bytes(b"other target")
    assert not user.request("/api/attacks", choice)[1]["references"]


def test_newly_available_comparison_requires_review_for_all_but_not_unrelated_choices(plugin_site, tmp_path):
    path = tmp_path / "pending.npz"
    pair = dict(json.loads(DEMO.read_text())["references"][0], path=str(path))
    user = visitor(plugin_site(model_catalog={"models": [], "references": [pair]}))
    choice = {"model": upload(user, BACKDOOR.read_bytes())[1]["id"], "simulator": "mock-sim"}
    code, partial = user.request("/api/propose", dict(choice, attacks="all"))
    assert code == 200 and "backdoor-trigger" in partial["excluded"]
    path.write_bytes(POLICY.read_bytes())
    assert user.request("/api/approve", approval(partial))[0] == 409
    code, proposal = user.request("/api/propose", dict(choice, attack="sensor-noise"))
    assert code == 200 and not proposal.get("reference")
    path.write_bytes(b"changed")
    code, run = user.request("/api/approve", approval(proposal))
    assert code == 202 and not await_report(user, run["id"]).get("reference")

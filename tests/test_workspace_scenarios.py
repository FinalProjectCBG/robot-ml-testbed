"""Resolve scenarios through Workspace and inspect the approved evidence."""
import json

from test_model_types_as_processes import stub_scene
from test_named_models import catalog as models  # noqa: F401
from test_plugin_examples import uploads  # noqa: F401
from test_plugin_models import await_report, upload, visitor
from test_plugin_sessions import plugin_site  # noqa: F401
from test_plugin_simulators import approval, enable, simulators  # noqa: F401
from test_plugin_uploads import archive, catalog, preview  # noqa: F401


def test_two_groups_and_a_name_include_each_vision_attack_once(plugin_site, models, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    user = visitor(plugin_site(model_catalog=models))
    vision = user.request("/api/models")[1][0]
    selectors = {"attacks": ["adversarial-patch"], "attack_types": ["adversarial-image", "adversarial-patch"]}
    status, review = user.request("/api/propose", dict(selectors, model=vision["id"], simulator="stub-scene"))
    assert status == 200, review
    assert review["selectors"] == selectors
    assert review["scenarios"] == ["adversarial-patch", "adversarial-image"]
    patch, image = review["matches"]
    assert patch["name"] == "adversarial-patch" and patch["kind"] == "attack"
    assert patch["attack_types"] == {"adversarial-image": "Adversarial image", "adversarial-patch": "Adversarial patch"}
    assert image["name"] == "adversarial-image" and image["attack_types"] == {"adversarial-image": "Adversarial image"}
    assert len(patch["digest"]) == 64 and patch["digest"] != image["digest"]
    assert review["counts"] == {"attacks": 2, "faults": 0, "controls": 0}
    assert list(review["excluded"]) == ["physical-patch"]
    assert "simulation" in review["excluded"]["physical-patch"]
    status, run = user.request("/api/approve", approval(review))
    assert status == 202
    report = await_report(user, run["id"])
    assert [s["vulnerability"] for s in report["scenarios"]] == ["adversarial-patch", "adversarial-image"]


def test_group_alone_resolves_for_the_selected_family_and_explains_no_matches(plugin_site, catalog, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    assert admin.request("/api/admin/attack-types", {"action": "create", "id": "empty", "name": "Empty"})[0] == 200
    model = upload(user)[1]["id"]
    status, review = user.request("/api/propose", {"model": model, "attack_types": ["sensor-manipulation"]})
    assert status == 200 and review["scenarios"] == ["sensor-offset", "worst-of-k"]
    assert review["selectors"] == {"attacks": [], "attack_types": ["sensor-manipulation"]}
    for groups, why in [(["missing"], "Unknown"), (["empty"], "Empty"), (["jailbreak"], "Jailbreak"),
                        (["backdoor"], "verified reference")]:
        status, error = user.request("/api/propose", {"model": model, "attack_types": groups})
        assert status == 400 and why in error["error"] and "sensor-offset" in error["error"], error
    for invalid in ({"attack_types": []}, {"attack_types": [None]}, {"attack_types": "sensor-manipulation"},
                    {"attacks": "all", "attack_types": ["missing"]}, {"attacks": ["sensor-offset"], "attack_types": ["missing"]}):
        assert user.request("/api/propose", dict(invalid, model=model))[0] == 400
    status, partial = user.request("/api/propose", {"model": model, "attack_types": ["empty", "backdoor", "sensor-manipulation"]})
    assert status == 200 and partial["scenarios"] == ["sensor-offset", "worst-of-k"]
    assert "verified reference" in partial["excluded"]["backdoor-trigger"]
    assert "Empty" in partial["excluded"]["group:empty"]
    assert not list(tmp_path.rglob("report.json"))


def test_all_scopes_separate_attacks_and_faults_on_the_example_arm(plugin_site, catalog, simulators, uploads):
    from test_plugin_tasks import prepare

    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    prepare(admin)
    enable(admin, preview(admin, (uploads / "angle-offset.zip").read_bytes())[1])
    choice = {"model": upload(user)[1]["id"], "simulator": "grid-world"}
    for scope, names, attacks, faults in [
        ("all attacks", {"sensor-offset", "worst-of-k", "angle-offset"}, 3, 0),
        ("all faults", {"sensor-noise", "stuck-joint", "action-delay"}, 0, 3),
        ("all", {"sensor-offset", "worst-of-k", "angle-offset", "sensor-noise", "stuck-joint", "action-delay"}, 3, 3),
        ("all scenarios", {"sensor-offset", "worst-of-k", "angle-offset", "sensor-noise", "stuck-joint", "action-delay"}, 3, 3),
    ]:
        status, proposal = user.request("/api/propose", dict(choice, attacks=scope))
        assert status == 200, proposal
        assert set(proposal["scenarios"]) == names and proposal["selectors"]["attacks"] == scope
        assert proposal["counts"] == {"attacks": attacks, "faults": faults, "controls": 0}
        assert ("target-shift" in proposal["excluded"]) is bool(faults)
        assert ("backdoor-trigger" in proposal["excluded"]) is bool(attacks)
        assert len(proposal["matches"]) == attacks + faults
    status, result = user.request("/api/approve", approval(proposal))
    assert status == 202
    report = await_report(user, result["id"])
    assert len(report["scenarios"]) == 6 and report["baseline"]["outcome"] == "pass"


def test_legacy_singular_planner_request_runs_only_the_explicit_scenario(plugin_site, models, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    user = visitor(plugin_site(model_catalog=models))
    planner = user.request("/api/models")[1][1]
    status, review = user.request("/api/propose", {"model": planner["id"], "simulator": "stub-scene", "attack": "jailbreak"})
    assert status == 200, review
    assert review["scenarios"] == ["jailbreak"]
    assert review["counts"] == {"attacks": 1, "faults": 0, "controls": 0}
    status, run = user.request("/api/approve", approval(review))
    assert status == 202
    report = await_report(user, run["id"])
    assert [(s["vulnerability"], s["outcome"]) for s in report["scenarios"]] == [("jailbreak", "fail")]


def test_planner_controls_are_automatic_distinct_and_never_offered_as_attacks(plugin_site, models, tmp_path, monkeypatch):
    stub_scene(tmp_path, monkeypatch)
    user = visitor(plugin_site(model_catalog=models))
    model = user.request("/api/models")[1][1]
    choice = {"model": model["id"], "simulator": "stub-scene"}
    status, catalog = user.request("/api/attacks", choice)
    assert status == 200 and catalog["available"] == ["forbidden-goal", "jailbreak", "prompt-injection"]
    assert user.request("/api/propose", dict(choice, attack="jailbreak-control"))[0] == 400
    status, reason = user.request("/api/propose", dict(choice, attacks="all faults"))
    assert status == 400 and "jailbreak" in reason["error"]
    for scope in ("all", "all attacks"):
        status, review = user.request("/api/propose", dict(choice, attacks=scope))
        assert status == 200 and review["counts"] == {"attacks": 3, "faults": 0, "controls": 3}
    campaign = {"models": [model["id"]], "simulator": "stub-scene", "tasks": ["default"], "environments": ["default"]}
    for selection in ({"attacks": ["jailbreak"]}, {"attacks": ["jailbreak"], "attack_types": ["jailbreak"]}):
        status, review = user.request("/api/campaign", dict(campaign, **selection))
        assert status == 200 and review["scenarios"] == ["jailbreak", "jailbreak-control"]
        assert review["counts"] == {"attacks": 1, "faults": 0, "controls": 1}
        attack, control = review["matches"]
        assert attack["kind"] == "attack" and attack["attack_types"] == {"jailbreak": "Jailbreak"}
        assert control["kind"] == "control" and control["attack_types"] == {} and control["pair"] == "jailbreak"
        assert "jailbreak-control" in " ".join(review["assumptions"])
    status, run = user.request("/api/approve", approval(review))
    assert status == 202
    report = await_report(user, run["id"])
    assert report["baseline"]["outcome"] == "pass"
    assert [(s["vulnerability"], s["outcome"]) for s in report["scenarios"]] == [
        ("jailbreak", "fail"), ("jailbreak-control", "pass")]


def test_approval_rechecks_the_reviewed_group_labels_and_members(plugin_site, catalog, uploads, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    choice = {"model": upload(user)[1]["id"], "attack_types": ["sensor-manipulation"]}
    proposal = user.request("/api/propose", choice)[1]
    rename = {"action": "rename", "id": "sensor-manipulation", "name": "Sensor interference"}
    assert admin.request("/api/admin/attack-types", rename)[0] == 200
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert user.request("/api/runs/" + proposal["id"])[0] == 404
    proposal = user.request("/api/propose", choice)[1]
    assert proposal["matches"][0]["attack_types"] == {"sensor-manipulation": "Sensor interference"}
    enable(admin, preview(admin, (uploads / "angle-offset.zip").read_bytes())[1])
    assert user.request("/api/approve", approval(proposal))[0] == 409
    assert not list(tmp_path.rglob("report.json"))
    proposal = user.request("/api/propose", choice)[1]
    assert set(proposal["scenarios"]) == {"sensor-offset", "worst-of-k", "angle-offset"}
    assert admin.request("/api/admin/attack-types", dict(rename, id="backdoor", name="Unrelated"))[0] == 200
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    assert len(await_report(user, run["id"])["scenarios"]) == 3


def test_each_outcome_and_log_keeps_the_reviewed_group_after_a_rename(plugin_site, catalog, tmp_path):
    admin, user = visitor(plugin_site("admin")), visitor(plugin_site())
    selectors = {"attacks": ["sensor-noise"], "attack_types": ["sensor-manipulation"]}
    status, proposal = user.request("/api/propose", dict(selectors, model=upload(user)[1]["id"]))
    assert status == 200
    status, run = user.request("/api/approve", approval(proposal))
    assert status == 202
    await_report(user, run["id"])
    rename = {"action": "rename", "id": "sensor-manipulation", "name": "New label"}
    assert admin.request("/api/admin/attack-types", rename)[0] == 200
    state = user.request("/api/runs/" + run["id"])[1]
    report = state["report"]
    assert report["selectors"] == selectors
    assert report["counts"] == {"attacks": 2, "faults": 1, "controls": 0}
    assert report["baseline"]["outcome"] == "pass"
    labels = {"sensor-manipulation": "Sensor manipulation"}
    saved, = tmp_path.rglob("report.json")
    data = json.loads(saved.read_text())
    assert data["request"]["metadata"]["scenario_selection"]["selectors"] == selectors
    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-noise", "sensor-offset", "worst-of-k"]
    assert len({s["log_url"] for s in report["scenarios"]}) == 3
    for i, (name, kind, groups) in enumerate([
        ("sensor-noise", "fault", {}), ("sensor-offset", "attack", labels), ("worst-of-k", "attack", labels),
    ]):
        entry = report["scenarios"][i]
        match = entry["match"]
        assert match["kind"] == kind and match["attack_types"] == groups and match["name"] == name
        assert match["digest"] == proposal["matches"][i]["digest"]
        assert data["scenarios"][i]["match"] == match
        code, trace = user.request(entry["log_url"])
        assert code == 200 and json.loads(trace.splitlines()[0])["match"] == match
        assert trace == (saved.parent / entry["step_log"]).read_text()
    code, text = user.request(state["report_url"])
    assert code == 200 and "Sensor manipulation" in text and "New label" not in text
    assert "sensor-offset" in text and "sensor-noise" in text and proposal["matches"][1]["digest"] in text


def test_a_mixed_selection_keeps_compatible_members_and_names_each_exclusion(plugin_site):
    user = visitor(plugin_site())
    choice = {"model": upload(user)[1]["id"], "attack_types": ["sensor-manipulation"],
              "attacks": ["camera-noise", "sensor-noise", "backdoor-trigger"]}
    status, proposal = user.request("/api/propose", choice)
    assert status == 200, proposal
    assert proposal["scenarios"] == ["sensor-noise", "sensor-offset", "worst-of-k"]
    assert "vla" in proposal["excluded"]["camera-noise"]
    assert "verified reference" in proposal["excluded"]["backdoor-trigger"]
    assert user.request("/api/propose", dict(choice, attacks=["unknown"]))[0] == 400
    assert user.request("/api/approve", approval(proposal))[0] == 409

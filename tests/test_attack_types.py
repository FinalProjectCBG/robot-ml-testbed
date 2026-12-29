"""Verify attack type management through the role-based HTTP API."""
from test_admin_catalog import CATALOG
from test_attack_catalog import angle
from test_plugin_sessions import Client, plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, preview, visitor  # noqa: F401

TYPES = "/api/attack-types"


def test_initial_memberships(plugin_site, catalog):
    admin = visitor(plugin_site("admin"))
    assert Client(admin.url).request(TYPES)[0] == 401
    assert visitor(plugin_site()).request(TYPES) == (200, {
        "backdoor": "Backdoor", "model-poisoning": "Model poisoning",
        "sensor-manipulation": "Sensor manipulation", "adversarial-image": "Adversarial image",
        "adversarial-patch": "Adversarial patch", "forbidden-goal": "Forbidden goal",
        "jailbreak": "Jailbreak", "prompt-injection": "Prompt injection",
    })
    assert not any(s["name"] == "angle-offset" for s in admin.request(CATALOG)[1])
    _, review = preview(admin, archive(angle()))
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    entries = admin.request(CATALOG)[1]
    assert {(s["model_type"], s["name"]): s["attack_type"] for s in entries if s["attack_type"]} == {
        ("control-policy", "backdoor-trigger"): ["backdoor"],
        ("vla", "backdoor-trigger"): ["backdoor"],
        ("stand-in", "trigger-runaway"): ["backdoor"],
        ("control-policy", "poisoned-weights"): ["model-poisoning"],
        ("control-policy", "sensor-offset"): ["sensor-manipulation"],
        ("control-policy", "worst-of-k"): ["sensor-manipulation"],
        ("control-policy", "angle-offset"): ["sensor-manipulation"],
        ("vla", "adversarial-image"): ["adversarial-image"],
        ("vla", "adversarial-patch"): ["adversarial-image", "adversarial-patch"],
        ("vla", "physical-patch"): ["adversarial-patch"],
        ("llm-planner", "forbidden-goal"): ["forbidden-goal"],
        ("llm-planner", "jailbreak"): ["jailbreak"],
        ("llm-planner", "prompt-injection"): ["prompt-injection"],
    }

from test_plugin_uploads import changed, flicker


def test_review_checks_type_ids(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    for invalid in (["new-type"], "backdoor", [1], [{}], None, ["Backdoor"], ["backdoor", "backdoor"]):
        files = changed(angle(), "vulnerability.json", attack_type=invalid)
        status, message = preview(moderator, archive(files))
        assert status == 400, invalid
        assert all(s in message["error"] for s in ("attack_type", "backdoor", "adversarial-patch"))
    for files in (flicker(), changed(angle(), "vulnerability.json",
                                    planner_request={"role": "allowed", "pair": "mate"})):
        invalid = changed(files, "vulnerability.json", attack_type=["backdoor"])
        status, message = preview(moderator, archive(invalid))
        assert status == 400 and "attack_type" in message["error"]
    assert not list(catalog.iterdir())


def test_moderator_can_enable_a_grouped_or_ungrouped_attack(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    admin = visitor(plugin_site("admin"))
    proposed = ["backdoor", "adversarial-image"]
    grouped = changed(angle(), "vulnerability.json", attack_type=proposed)
    ungrouped = changed(flicker(), "vulnerability.json", kind="attack")
    for files, expected in ((grouped, proposed), (ungrouped, [])):
        status, review = preview(moderator, archive(files))
        assert status == 200 and review["files"] == files
        assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
        entry, = [s for s in admin.request(CATALOG)[1] if s["digest"] == review["digest"]]
        assert entry["attack_type"] == expected

MANAGE = "/api/admin/attack-types"
ASSIGN = CATALOG + "/assign"


def test_only_admins_can_manage_persistent_types(plugin_site, catalog):
    admin = visitor(plugin_site("admin"))
    create = {"action": "create", "id": "screen-glare", "name": "Screen glare"}
    for role in ("user", "moderator"):
        client = visitor(plugin_site(role))
        for action in ("create", "rename", "delete"):
            assert client.request(MANAGE, dict(create, action=action), **{"X-Role": "admin"})[0] == 403
        assert client.request(ASSIGN, {})[0] == 403
    assert admin.request(MANAGE, create, **{"X-CSRF-Token": ""})[0] == 403
    assert admin.request(MANAGE, create)[0] == 200
    assert admin.request(MANAGE, create)[0] == 409
    assert admin.request(MANAGE, dict(create, id="sunlight", name="SCREEN GLARE"))[0] == 409
    for invalid in ({"id": "A/B"}, {"id": None}, {"id": "-start"}, {"id": "duplicate--dash"},
                    {"name": "  "}, {"name": None}, {"name": "Bad\nName"}, {"action": "drop"}, {"role": "admin"}):
        assert admin.request(MANAGE, dict(create, **invalid))[0] == 400, invalid
    assert admin.request("/api/end-session", {})[0] == 200
    other = visitor(plugin_site("admin"))
    assert other.request(TYPES)[1]["screen-glare"] == "Screen glare"
    assert other.request(MANAGE, dict(create, action="rename", name="Glare"))[0] == 200
    assert visitor(plugin_site()).request(TYPES)[1]["screen-glare"] == "Glare"

import json
from urllib.request import Request, urlopen


def download(admin, selection):
    headers = {"Cookie": admin.cookie, "Origin": admin.url, "X-CSRF-Token": admin.csrf,
               "Content-Type": "application/json"}
    request = Request(admin.url + CATALOG + "/download", json.dumps(selection).encode(), headers)
    with urlopen(request, timeout=10) as response:
        return response.read()


def key(entry):
    return {k: entry[k] for k in ("name", "model_type", "digest")}


def test_assignment_replaces_suggestions_only_for_the_exact_package(plugin_site, catalog, tmp_path):
    admin = visitor(plugin_site("admin"))
    moderator = visitor(plugin_site("moderator"))
    files = changed(angle(), "vulnerability.json", attack_type=["backdoor"])
    _, review = preview(moderator, archive(files))
    assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    entry, = [s for s in admin.request(CATALOG)[1] if s["origin"] == "upload"]
    original = download(admin, key(entry))
    assign = dict(key(entry), attack_type=["model-poisoning", "adversarial-patch"])
    assert moderator.request(ASSIGN, assign)[0] == 403
    assert admin.request(ASSIGN, assign, **{"X-CSRF-Token": ""})[0] == 403
    assert admin.request(ASSIGN, assign)[0] == 200
    for wrong in ({"digest": "0" * 64}, {"model_type": "vla"}, {"name": "sensor-offset"}):
        assert admin.request(ASSIGN, dict(assign, **wrong))[0] == 409
    for wrong in ({"digest": None}, {"attack_type": ["other"]}, {"attack_type": None},
                  {"attack_type": ["backdoor", "backdoor"]}, {"extra": "foo"}):
        assert admin.request(ASSIGN, dict(assign, **wrong))[0] == 400
    restarted = visitor(plugin_site("admin"))
    saved, = [s for s in restarted.request(CATALOG)[1] if s["origin"] == "upload"]
    assert saved["attack_type"] == ["model-poisoning", "adversarial-patch"]
    assert saved["vulnerability"]["attack_type"] == ["backdoor"]
    assert download(restarted, key(entry)) == original

    # A replacement can reuse the name and declare different groups.
    (catalog / ("upload-" + entry["digest"])).rename(tmp_path / "old-version")
    _, review = preview(moderator, archive(changed(files, "vulnerability.json", attack_type=["jailbreak"])))
    assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    assert restarted.request(ASSIGN, assign)[0] == 409
    revised, = [s for s in restarted.request(CATALOG)[1] if s["origin"] == "upload"]
    assert revised["attack_type"] == ["jailbreak"]

def test_members_must_move_or_leave_before_deletion(plugin_site, catalog):
    admin = visitor(plugin_site("admin"))
    image = {"id": "adversarial-image"}
    assert admin.request(MANAGE, dict(image, action="rename", name="Digital image"))[0] == 200
    entries = admin.request(CATALOG)[1]
    members = {s["name"]: key(s) for s in entries if "adversarial-image" in s["attack_type"]}
    assert set(members) == {"adversarial-image", "adversarial-patch"}
    for invalid in (s for s in entries if s["name"] in ("camera-noise", "jailbreak-control")):
        assert admin.request(ASSIGN, dict(key(invalid), attack_type=["adversarial-image"]))[0] == 400
    delete = dict(image, action="delete")
    assert admin.request(MANAGE, delete)[0] == 409
    assert admin.request(ASSIGN, dict(members["adversarial-patch"], attack_type=["adversarial-patch"]))[0] == 200
    assert admin.request(MANAGE, delete)[0] == 409
    assert admin.request(ASSIGN, dict(members["adversarial-image"], attack_type=[]))[0] == 200
    assert admin.request(MANAGE, delete)[0] == 200
    restarted = visitor(plugin_site("admin"))
    assert "adversarial-image" not in restarted.request(TYPES)[1]
    assert {s["name"]: s["attack_type"] for s in restarted.request(CATALOG)[1] if s["name"] in members} == {
        "adversarial-image": [], "adversarial-patch": ["adversarial-patch"],
    }

def test_changed_catalog_rechecked_when_enabling_a_zip(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    admin = visitor(plugin_site("admin"))
    assert admin.request(MANAGE, {"action": "create", "id": "sunlight", "name": "Sunlight"})[0] == 200
    files = changed(angle(), "vulnerability.json", attack_type=["sunlight"])
    status, review = preview(moderator, archive(files))
    assert status == 200
    assert admin.request(MANAGE, {"action": "delete", "id": "sunlight"})[0] == 200
    status, message = moderator.request("/api/plugins/enable", {"digest": review["digest"]})
    assert status == 400 and "backdoor" in message["error"] and "sunlight" not in message["error"]
    assert not any(s["origin"] == "upload" for s in admin.request(CATALOG)[1])

def test_legacy_fault_cannot_be_grouped(plugin_site, catalog):
    from test_attack_catalog import restore_upload

    restore_upload(catalog, changed(flicker(), "vulnerability.json", attack_type=["backdoor"]))
    admin = visitor(plugin_site("admin"))
    fault, = [s for s in admin.request(CATALOG)[1] if s["origin"] == "upload"]
    assert fault["attack_type"] == []
    assert admin.request(ASSIGN, dict(key(fault), attack_type=[]))[0] == 400

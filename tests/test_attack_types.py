"""Verify attack type management through the role-based HTTP API."""
from io import BytesIO
import json
from urllib.request import Request, urlopen
from zipfile import ZipFile

from test_admin_catalog import CATALOG
from test_attack_catalog import angle
from test_plugin_sessions import Client, plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, changed, flicker, preview, visitor  # noqa: F401

TYPES = "/api/attack-types"
MANAGE = "/api/admin/attack-types"
ASSIGN = CATALOG + "/assign"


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
    assert json.loads(angle()["manifest.json"])["attack_type"] == ["sensor-manipulation"]
    _, review = preview(admin, archive(angle()))
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    entries = admin.request(CATALOG)[1]
    expected = {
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
    assert {(s["model_type"], s["name"]): s["attack_type"] for s in entries if s["attack_type"]} == expected
    for entry in entries:
        with ZipFile(BytesIO(download(admin, key(entry)))) as package:
            manifest = json.loads(package.read("manifest.json"))
            assert "attack_type" not in json.loads(package.read("vulnerability.json"))
            identity = entry["model_type"], entry["name"]
            if identity in expected:
                assert manifest["attack_type"] == expected[identity]
            else:
                assert "attack_type" not in manifest


def test_review_checks_type_ids(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    for invalid in (["new-type"], "backdoor", [1], [{}], None, ["Backdoor"], ["backdoor", "backdoor"]):
        files = changed(angle(), attack_type=invalid)
        status, message = preview(moderator, archive(files))
        assert status == 400, invalid
        assert all(s in message["error"] for s in ("attack_type", "manifest.json", "backdoor", "adversarial-patch"))
    for files in (flicker(), changed(angle(), "vulnerability.json",
                                    planner_request={"role": "allowed", "pair": "mate"})):
        invalid = changed(files, attack_type=["backdoor"])
        status, message = preview(moderator, archive(invalid))
        assert status == 400 and "attack_type" in message["error"]
    for misplaced in (["backdoor"], [], None):
        invalid = changed(angle(), "vulnerability.json", attack_type=misplaced)
        status, message = preview(moderator, archive(invalid))
        assert status == 400 and all(s in message["error"] for s in ("manifest.json", "vulnerability.json", "backdoor"))
    assert not list(catalog.iterdir())


def test_moderator_can_enable_a_grouped_or_ungrouped_attack(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    admin = visitor(plugin_site("admin"))
    declared = ["backdoor", "adversarial-image"]
    grouped = changed(angle(), attack_type=declared)
    ungrouped = changed(flicker(), "vulnerability.json", kind="attack")
    for files, expected in ((grouped, declared), (ungrouped, [])):
        status, review = preview(moderator, archive(files))
        assert status == 200 and review["files"] == files
        assert review["attack_types"] == ({"backdoor": "Backdoor", "adversarial-image": "Adversarial image"}
                                           if expected else {})
        assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
        entry, = [s for s in admin.request(CATALOG)[1] if s["digest"] == review["digest"]]
        assert entry["attack_type"] == expected
        assert "attack_type" not in entry["vulnerability"]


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


def download(admin, selection):
    headers = {"Cookie": admin.cookie, "Origin": admin.url, "X-CSRF-Token": admin.csrf,
               "Content-Type": "application/json"}
    request = Request(admin.url + CATALOG + "/download", json.dumps(selection).encode(), headers)
    with urlopen(request, timeout=10) as response:
        return response.read()


def key(entry):
    return {k: entry[k] for k in ("name", "model_type", "digest")}


def test_only_a_revised_manifest_can_change_membership(plugin_site, catalog, tmp_path):
    admin = visitor(plugin_site("admin"))
    moderator = visitor(plugin_site("moderator"))
    files = changed(angle(), attack_type=["backdoor"])
    _, review = preview(moderator, archive(files))
    assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    entry, = [s for s in admin.request(CATALOG)[1] if s["origin"] == "upload"]
    original = download(admin, key(entry))
    assign = dict(key(entry), attack_type=["model-poisoning", "adversarial-patch"])
    assert moderator.request(ASSIGN, assign)[0] == 403
    assert admin.request(ASSIGN, assign, **{"X-CSRF-Token": ""})[0] == 403
    assert admin.request(ASSIGN, assign)[0] == 404
    assert admin.request(MANAGE, dict(assign, action="assign"))[0] == 400
    assert admin.request(MANAGE, {"action": "rename", "id": "backdoor", "name": "Hidden trigger"})[0] == 200
    restarted = visitor(plugin_site("admin"))
    saved, = [s for s in restarted.request(CATALOG)[1] if s["origin"] == "upload"]
    assert restarted.request(TYPES)[1]["backdoor"] == "Hidden trigger"
    assert saved["attack_type"] == ["backdoor"]
    assert "attack_type" not in saved["vulnerability"]
    assert download(restarted, key(entry)) == original
    with ZipFile(BytesIO(original)) as package:
        assert {n: package.read(n).decode() for n in package.namelist()} == files

    # A replacement can reuse the name and declare different groups.
    (catalog / ("upload-" + entry["digest"])).rename(tmp_path / "old-version")
    _, review = preview(moderator, archive(changed(files, attack_type=["jailbreak"])))
    assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    assert restarted.request(CATALOG + "/download", key(entry))[0] == 409
    revised, = [s for s in restarted.request(CATALOG)[1] if s["origin"] == "upload"]
    assert revised["attack_type"] == ["jailbreak"]


def test_bundled_or_installed_manifests_block_deletion(plugin_site, catalog):
    admin = visitor(plugin_site("admin"))
    image = {"id": "adversarial-image"}
    assert admin.request(MANAGE, dict(image, action="rename", name="Digital image"))[0] == 200
    entries = admin.request(CATALOG)[1]
    members = {s["name"]: key(s) for s in entries if "adversarial-image" in s["attack_type"]}
    assert set(members) == {"adversarial-image", "adversarial-patch"}
    assert admin.request(MANAGE, dict(image, action="delete"))[0] == 409
    assert admin.request(MANAGE, {"action": "create", "id": "custom", "name": "Custom"})[0] == 200
    _, review = preview(admin, archive(changed(angle(), attack_type=["custom", "backdoor"])))
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    delete = {"action": "delete", "id": "custom"}
    assert admin.request(MANAGE, delete)[0] == 409
    # A damaged module can hide an installed entry from search. Its manifest still declares the type.
    (catalog / ("upload-" + review["digest"]) / "offset.py").write_text("# changed")
    restarted = visitor(plugin_site("admin"))
    assert restarted.request(MANAGE, delete)[0] == 409
    assert restarted.request(TYPES)[1]["custom"] == "Custom"


def test_changed_catalog_rechecked_when_enabling_a_zip(plugin_site, catalog):
    moderator = visitor(plugin_site("moderator"))
    admin = visitor(plugin_site("admin"))
    assert admin.request(MANAGE, {"action": "create", "id": "sunlight", "name": "Sunlight"})[0] == 200
    files = changed(angle(), attack_type=["sunlight"])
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
    assert admin.request(ASSIGN, dict(key(fault), attack_type=[]))[0] == 404

from test_attack_catalog import policy_manifest  # noqa: F401


def test_built_in_downloads_follow_only_manifest_metadata(plugin_site, catalog, policy_manifest):
    admin = visitor(plugin_site("admin"))
    model = json.loads(policy_manifest.read_text())
    model["attack_manifests"]["sensor-offset"] = {"attack_type": ["backdoor", "jailbreak"]}
    model["vulnerabilities"][0]["attack_type"] = ["adversarial-image"]
    policy_manifest.write_text(json.dumps(model))
    entry, = [s for s in admin.request(CATALOG)[1] if s["name"] == "sensor-offset"]
    assert entry["attack_type"] == ["backdoor", "jailbreak"]
    with ZipFile(BytesIO(download(admin, key(entry)))) as package:
        assert json.loads(package.read("manifest.json"))["attack_type"] == ["backdoor", "jailbreak"]
        assert "attack_type" not in json.loads(package.read("vulnerability.json"))

    model["attack_manifests"] = []
    policy_manifest.write_text(json.dumps(model))
    status, entries = admin.request(CATALOG)
    assert status == 200 and any(s["name"] == "adversarial-image" for s in entries)

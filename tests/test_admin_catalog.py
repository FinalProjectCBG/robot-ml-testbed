"""Only the admin can inspect the full database and fetch reviewed packages."""
from io import BytesIO
import json
from urllib.request import Request, urlopen
from zipfile import ZipFile

from test_plugin_sessions import Client, plugin_site  # noqa: F401
from test_plugin_uploads import archive, catalog, flicker, preview, visitor  # noqa: F401


CATALOG = "/api/admin/attacks"


def test_admin_can_query_the_database_but_other_roles_cannot(plugin_site, catalog):
    base = plugin_site("admin")
    assert Client(base).request(CATALOG)[0] == 401
    for role in ("user", "moderator"):
        client = visitor(plugin_site(role))
        assert client.request(CATALOG, **{"X-Role": "admin"})[0] == 403
    admin = visitor(base)
    status, scenarios = admin.request(CATALOG)
    assert status == 200
    assert len(scenarios) == 26
    assert [s["name"] for s in scenarios if s["model_type"] == "vla"] == [
        "camera-noise", "adversarial-image", "adversarial-patch", "backdoor-trigger",
        "lighting-change", "stale-frames", "physical-patch", "silent-drift", "unexpected-release",
    ]
    assert admin.headers["Cache-Control"] == "no-store"
    assert {s["model_type"] for s in scenarios if s["name"] == "sensor-noise"} == {"stand-in", "control-policy"}
    assert {s["origin"] for s in scenarios} == {"built-in"}


def test_only_admin_can_fetch_the_exact_newly_enabled_zip(plugin_site, catalog):
    admin = visitor(plugin_site("admin"))
    moderator = visitor(plugin_site("moderator"))
    files = flicker()
    _, review = preview(moderator, archive(files))
    assert len(admin.request(CATALOG)[1]) == 26
    assert moderator.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    uploaded, = [s for s in admin.request(CATALOG)[1] if s["origin"] == "upload"]
    assert uploaded["name"] == "brightness-flicker" and uploaded["digest"] == review["digest"]
    path = CATALOG + "/download"
    selection = {"model_type": "vla", "name": "brightness-flicker", "digest": uploaded["digest"]}
    for client in (moderator, visitor(plugin_site())):
        assert client.request(path, selection)[0] == 403
    assert admin.request(path, selection, **{"X-CSRF-Token": ""})[0] == 403
    assert admin.request(path, dict(selection, digest=None))[0] == 400
    assert admin.request(path, dict(selection, file="../manifest.json"))[0] == 400
    assert admin.request(path, dict(selection, digest="a" * 64))[0] == 409
    assert admin.request(path, dict(selection, model_type="stand-in"))[0] == 409
    headers = {"Cookie": admin.cookie, "Origin": admin.url, "X-CSRF-Token": admin.csrf, "Content-Type": "application/json"}
    with urlopen(Request(admin.url + path, json.dumps(selection).encode(), headers), timeout=10) as response:
        assert response.headers["Content-Type"] == "application/zip"
        assert response.headers["Cache-Control"] == "no-store"
        with ZipFile(BytesIO(response.read())) as package:
            assert {n: package.read(n).decode() for n in package.namelist()} == files
    assert admin.request("/api/end-session", {})[0] == 200
    assert admin.request(path, selection)[0] == 401

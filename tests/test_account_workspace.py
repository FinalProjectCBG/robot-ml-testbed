"""Shared Workspace through the account website and real session cookies."""
import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending
from test_plugin_sessions import Client, plugin_site  # noqa: F401


@pytest.fixture
def lab(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    waiting = pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    return base, admin, waiting


def test_workspace_and_add_plugin_require_fresh_access_and_the_right_role(lab):
    base, admin, waiting = lab
    for visitor, status in ((Client(base), 401), (waiting, 403), (pending(base, "jo"), 403)):
        for path in ("/workspace", "/plugins.html", "/plugins.js", "/api/session", "/api/models"):
            assert visitor.request(path, **{"X-Role": "admin"})[0] == status
    user = demo_user(base)
    status, page = user.request("/workspace")
    assert status == 200 and "Test a model" in page
    assert user.request("/plugins.html", **{"X-Role": "admin"})[0] == 403
    assert admin.request("/plugins.html")[0] == 200
    assert user.request("/plugins.js")[0] == 200
    assert user.request("/api/session")[1]["role"] == "user"
    assert user.request("/api/session", {"role": "admin"})[0] == 400
    assert user.request("/api/session", {}, **{"X-Role": "admin"})[1]["role"] == "user"
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    assert user.request("/workspace")[0] == 401
    assert demo_user(base).request("/plugins.html")[0] == 200


def test_models_belong_only_to_this_login_and_operator_routes_stay_private(lab):
    from test_plugin_models import upload

    base, admin, waiting = lab
    user = demo_user(base)
    assert upload(waiting)[0] == 403
    status, model = upload(user)
    assert status == 201 and model["name"] == "Reach.npz"
    assert "machine" not in model and "path" not in model
    for other in (admin, demo_user(base)):
        assert other.request("/api/models") == (200, [])
        assert other.request("/api/new-run", {}, **{"X-CSRF-Token": user.csrf})[0] == 403
    for visitor in (user, admin):
        for path in ("/api/machines", "/api/agent-llm", "/api/message", "/api/tools", "/api/command",
                     "/api/workspace/chat", "/runs/1/report.json", "/api/runs/1", "/api/runs/1/replay",
                     "/api/runs/1/report", "/api/runs/1/log", "/api/runs/1/../../config/agent-llm.json"):
            assert visitor.request(path)[0] == 404
            assert visitor.request(path, {"machine": "lab", "role": "admin"})[0] == 404
    assert user.request("/api/new-run", {"role": "admin"})[0] == 400
    assert user.request("/api/new-run", {})[0] == 200
    assert user.request("/api/models") == (200, [model])


from test_plugin_simulators import grid, preview_simulator, simulators  # noqa: F401
from test_plugin_uploads import archive, catalog, flicker, preview  # noqa: F401


def test_review_is_private_and_neither_moderator_nor_admin_can_activate_code(lab, catalog, simulators, tmp_path):
    base, admin, _ = lab
    user = demo_user(base)
    sentinel = tmp_path / "ran"
    attack = flicker()
    attack["flicker.py"] += f"\nopen({str(sentinel)!r}, 'w').close()\n"
    assert preview(user, archive(attack))[0] == 403
    assert preview_simulator(user, grid())[0] == 403
    assert user.request("/api/plugins/enable", {"role": "admin"})[0] == 403
    assert user.request("/api/examples/angle-offset.zip")[0] == 403
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    moderator = demo_user(base)
    for reviewer in (moderator, admin):
        for kind, files in (("attack", attack), ("simulator", grid())):
            status, review = preview(reviewer, archive(files)) if kind == "attack" else preview_simulator(reviewer, files)
            assert status == 200 and review["files"] == files and review["kind"] == kind
            expected = "isolated worker" if reviewer is admin else "Plugin checks are unavailable"
            assert expected in review["warning"]
            assert ("worker" in review["warning"]) == (reviewer is admin)
            approval = {"digest": review["digest"]}
            assert demo_user(base, "alex").request("/api/plugins/enable", approval)[0] == 409
            status, blocked = reviewer.request("/api/plugins/enable", approval)
            assert status == 503 and expected in blocked["error"]
            assert ("worker" in blocked["error"]) == (reviewer is admin)
            assert reviewer.request("/api/plugins/discard", approval)[0] == 200
            assert reviewer.request("/api/plugins/enable", approval)[0] == 409
    assert not sentinel.exists() and not list(catalog.iterdir()) and not list(simulators.iterdir())
    stale = preview(moderator, archive(attack))[1]
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="user"))[0] == 200
    assert moderator.request("/api/plugins/enable", {"digest": stale["digest"]})[0] == 401


def test_admin_manages_attack_types_and_shares_only_the_catalog_choices(lab, catalog):
    base, admin, _ = lab
    edit = {"action": "create", "id": "lab-offset", "name": "Lab offset"}
    for role in ("user", "moderator"):
        if role == "moderator":
            assert admin.request("/api/admin/accounts", decision(account(admin), "role", role=role))[0] == 200
        viewer = demo_user(base)
        for path, body in (("/api/admin/attacks", None), ("/api/admin/attacks/download", {}),
                           ("/api/admin/attack-types", edit), ("/api/plugins/task", {}),
                           ("/api/plugins/environment", {})):
            assert viewer.request(path, body, **{"X-Role": "admin"})[0] == 403
    assert admin.request("/api/admin/attack-types", edit)[0] == 200
    assert viewer.request("/api/attack-types")[1]["lab-offset"] == "Lab offset"
    status, entries = admin.request("/api/admin/attacks")
    assert status == 200 and "sensor-offset" in {entry["name"] for entry in entries}


def test_fresh_account_process_never_imports_an_operator_chat_plugin(tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(__file__).resolve().parents[1]
    shutil.copytree(repo / "testbed", tmp_path / "testbed")
    (tmp_path / "scripts").mkdir()
    shutil.copy(repo / "scripts/account_ui.py", tmp_path / "scripts")
    plugin = tmp_path / "llm_backends" / "lab"
    plugin.mkdir(parents=True)
    (plugin / "manifest.json").write_text(
        '{"name":"lab","description":"lab","module":"backend.py","settings":[],"requires_key":false}')
    marker = tmp_path / "operator-code-imported"
    (plugin / "backend.py").write_text(f"open({str(marker)!r}, 'w').close()")
    args = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path),
            "--port", "0"]
    with subprocess.Popen(args, cwd=tmp_path, stdout=subprocess.PIPE, text=True) as server:
        try:
            site = server.stdout.readline().split()[3]
            admin = first_admin(site, tmp_path)
            assert admin.request("/api/session")[0] == 200
            assert admin.request("/api/models") == (200, [])
            assert admin.request("/api/runs/1")[0] == 404
            assert not marker.exists()
        finally:
            server.terminate()


def test_demo_admin_edits_survive_restarts_but_never_change_the_operator_catalog(
        lab, account_site, catalog, plugin_site):
    from test_plugin_models import visitor

    base, admin, _ = lab
    result, _ = admin.request("/api/admin/attack-types", {"action": "rename", "id": "sensor-manipulation",
                                                        "name": "Changed in lab"})
    assert result == 200
    assert demo_user(account_site(offline_demo=True)).request("/api/attack-types")[1][
        "sensor-manipulation"] == "Changed in lab"
    assert visitor(plugin_site()).request("/api/attack-types")[1]["sensor-manipulation"] == "Sensor manipulation"


def test_admin_reviews_and_shares_data_for_declared_simulators_without_loading_them(
        lab, tmp_path, simulators, plugin_site):
    import json
    from test_plugin_models import visitor
    from test_plugin_simulators import preset
    from test_plugin_tasks import task

    base, admin, _ = lab
    user = demo_user(base)
    marker = tmp_path / "executed"
    folder = simulators / "lab"
    folder.mkdir()
    manifest = {"name": "lab", "description": "An arm", "test_level": "simulation",
                "capabilities": ["joint-state", "joint-command"], "action_space": "joint-velocity",
                "options": ["target"], "module": "sim.py", "class": "LabArm", "task_instruction": "reach the target"}
    (folder / "manifest.json").write_text(json.dumps(manifest))
    (folder / "sim.py").write_text(f"open({str(marker)!r}, 'w').close()")
    status, choices = user.request("/api/simulators")
    assert status == 200 and "lab" in choices and "hardware" not in choices
    for item in [preset(simulator="lab"), task(simulator="lab", environments=["east"]),
                 preset(simulator="mock-sim")]:
        path = "/api/plugins/" + item["kind"]
        assert admin.request(path, dict(item, command="untrusted"))[0] == 400
        status, review = admin.request(path, item)
        assert status == 200 and review["name"] == item["label"]
        approval = {"digest": review["digest"]}
        assert demo_user(base, "alex").request("/api/plugins/enable", approval)[0] == 409
        assert admin.request("/api/plugins/enable", approval)[0] == 201
    shared = user.request("/api/simulators")[1]
    assert shared["lab"][1]["label"] == "East target"
    status, tasks = user.request("/api/tasks", {"simulator": "lab", "environment": "east"})
    assert status == 200 and {"id": "reach", "label": "Reach the mark"} in tasks
    assert not marker.exists()
    assert visitor(plugin_site()).request("/api/simulators")[1]["mock-sim"] == [{"id": "default", "label": "Default"}]


def test_model_picker_lists_enabled_attack_metadata_without_importing_code(lab, catalog, tmp_path):
    import hashlib
    import json
    from test_plugin_uploads import joint_files

    base, admin, _ = lab
    marker = tmp_path / "imported"
    files = joint_files()
    files["flicker.py"] += f"\nopen({str(marker)!r}, 'w').close()\n"
    # A reviewed package already present at startup. Use the documented folder layout.
    hashes = {key: hashlib.sha256(text.encode()).hexdigest() for key, text in files.items()}
    folder = catalog / ("upload-" + hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest())
    folder.mkdir()
    for name, contents in files.items():
        (folder / name).write_text(contents)
    for client in (admin, demo_user(base)):
        status, attacks = client.request("/api/attacks", {"simulator": "mock-sim"})
        assert status == 200 and {"joint-drift", "sensor-offset"} <= set(attacks["available"])
        assert "flicker.py" not in str(attacks) and str(tmp_path) not in str(attacks)
        assert not marker.exists()


def test_review_uses_real_choices_but_only_the_owner_can_reach_the_worker_block(lab, tmp_path):
    from test_plugin_models import upload

    base, admin, _ = lab
    user = demo_user(base)
    model = upload(user)[1]
    selection = {"models": [model["id"]], "simulator": "mujoco", "environments": ["long-arm"],
                 "tasks": ["default"], "attacks": ["sensor-offset"]}
    assert admin.request("/api/propose", selection)[0] == 404
    assert user.request("/api/campaign", dict(selection, machine="lab"))[0] == 400
    for path, body in (("/api/campaign", selection), ("/api/propose", selection),
                       ("/api/propose", {"model": model["id"], "attack": "sensor-offset"})):
        status, proposal = user.request(path, body)
        assert status == 200 and proposal["scenarios"] == ["sensor-offset"]
        assert proposal["environment"] == body.get("simulator", "mock-sim")
        assert proposal["models"] == [model] and "launch_recipe" not in str(proposal)
        assert str(tmp_path) not in str(proposal) and "machine" not in proposal
        approval = {"id": proposal["id"], "digest": proposal["digest"]}
        assert admin.request("/api/approve", approval)[0] == 409
        assert user.request("/api/approve", dict(approval, role="admin"))[0] == 409
        status, blocked = user.request("/api/approve", approval)
        assert status == 503 and "Testing is unavailable" in blocked["error"] and "worker" not in blocked["error"]
        for client in (admin, user):
            for link in ("", "/1/report", "/1/log-0", "/1/replay"):
                assert client.request("/api/runs/" + proposal["id"] + link)[0] == 404
        assert user.request("/api/campaign/discard", {"id": proposal["id"]})[0] == 200
        assert user.request("/api/approve", approval)[0] == 409
    assert user.request("/api/session")[1]["active_run"] is None
    assert not list(tmp_path.rglob("report.json"))


def test_chrome_shows_private_setup_and_worker_limits_for_each_role(lab, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    from test_plugin_models import POLICY
    base, admin, _ = lab

    def workspace(name):
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page.set_default_timeout(5000)
        page.goto(base)
        page.locator("#sign-in").click()
        page.locator("#demo-user").select_option(name)
        page.locator("#demo-continue").click()
        page.get_by_role("link", name="Open Workspace").click()
        expect(page.locator("#workspace")).to_be_visible()
        expected = "isolated worker" if name == "alex" else "Review and approve"
        expect(page.locator("#worker-note")).to_contain_text(expected)
        expect(page.locator("#connection")).not_to_be_visible()
        expect(page.locator("#demo")).to_be_visible()
        return page

    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        expect = sync_api.expect
        user = workspace("maya")
        expect(user.locator("#switch-screen")).not_to_be_visible()
        assert user.request.get(base + "/plugins.html").status == 403
        user.locator("#upload-model").set_input_files(POLICY)
        expect(user.locator("#review-test")).to_be_enabled()
        user.locator("#simulator").select_option("mujoco")
        user.locator("#attack").select_option("sensor-offset")
        user.locator("#review-test").click()
        expect(user.locator("#review-model")).to_have_text("bc_policy.npz")
        expect(user.locator("#review-scenarios")).to_contain_text("mujoco")
        expect(user.locator("#approve-test")).to_be_disabled()
        expect(user.locator("#launch")).not_to_be_visible()
        user.locator("#end-session").click()
        expect(user.locator("#sign-in")).to_be_visible()
        assert user.request.get(base + "/workspace").status == 401

        assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
        reviewer = workspace("maya")
        expect(reviewer.locator("#model")).not_to_contain_text("bc_policy.npz")
        reviewer.get_by_role("link", name="Add plugin").click()
        expect(reviewer.locator("#manage-plugins")).to_be_visible()
        expect(reviewer.locator("#open-catalog")).not_to_be_visible()
        expect(reviewer.locator("#upload-data")).not_to_be_visible()
        guide = reviewer.locator("#simulator-guide").text_content()
        assert "MuJoCo" in guide and "execution machine" not in guide
        reviewer.get_by_role("button", name="Attack manifest").click()
        expect(reviewer.locator("#attack-guide")).not_to_contain_text("host’s permissions")
        expect(reviewer.locator("#attack-guide")).to_contain_text("isolated check")
        expect(reviewer.locator("#attack-guide")).not_to_contain_text("worker")
        with reviewer.expect_download() as download:
            reviewer.get_by_role("link", name="Download angle-offset.zip").click()
        package = tmp_path / "angle-offset.zip"
        download.value.save_as(package)
        reviewer.locator("#attack-guide button").click()
        reviewer.locator("#upload-attack").set_input_files(package)
        expect(reviewer.locator("#review-heading")).to_have_text("Review attack")
        expect(reviewer.locator("#plugin-warning")).to_contain_text("Plugin checks are unavailable")
        expect(reviewer.locator("#plugin-warning")).not_to_contain_text("worker")
        expect(reviewer.locator("#enable-plugin")).to_be_disabled()
        reviewer.locator("#dismiss-plugin").click()
        reviewer.get_by_role("link", name="Workspace", exact=True).click()
        expect(reviewer.locator("#workspace")).to_be_visible()

        manager = workspace("alex")
        manager.locator("#switch-screen").click()
        expect(manager.locator("#open-catalog")).to_be_visible()
        expect(manager.locator("#upload-data")).to_be_visible()
        manager.locator("#upload-environment").set_input_files({
            "name": "east.json", "mimeType": "application/json",
            "buffer": b'{"kind":"environment","id":"east","label":"East target","simulator":"mock-sim","options":{"target":[1,-0.5]}}'})
        manager.get_by_role("button", name="Enable environment").click()
        expect(manager.locator("#installed-name")).to_contain_text("East target")
        reviewer.locator("#refresh-attacks").click()
        expect(reviewer.locator("#environment")).to_contain_text("East target")
        browser.close()


def test_slow_publication_rechecks_the_current_role_after_receiving_the_body(lab, simulators):
    import http.client
    import json
    import time
    from test_plugin_simulators import preset

    base, alex, _ = lab
    assert alex.request("/api/admin/accounts", decision(account(alex), "role", role="admin"))[0] == 200
    maya = demo_user(base)
    status, review = maya.request("/api/plugins/environment", preset(simulator="mock-sim"))
    assert status == 200
    body = json.dumps({"digest": review["digest"]}).encode()
    conn = http.client.HTTPConnection(base.split("://")[1], timeout=5)
    conn.request("POST", "/api/plugins/enable", body[:1], {"Content-Type": "application/json",
                 "Origin": base, "Cookie": maya.cookie, "X-CSRF-Token": maya.csrf, "Content-Length": str(len(body))})
    time.sleep(0.1)
    assert alex.request("/api/admin/accounts", decision(account(alex), "role", role="moderator"))[0] == 200
    conn.send(body[1:])
    response = conn.getresponse()
    assert response.status in (401, 403)
    conn.close()
    assert "East target" not in str(alex.request("/api/simulators")[1])


def test_workspace_pages_omit_operator_tools_and_unauthorized_plugin_controls(lab):
    base, admin, _ = lab
    user = demo_user(base)
    workspace = user.request("/workspace")[1]
    assert "Machine availability" not in workspace
    assert "Upload attack ZIP" not in workspace and "Manage attack types" not in workspace
    assert user.request("/plugin-zip.js")[0] == 403
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    reviewer = demo_user(base)
    plugins = reviewer.request("/plugins.html")[1]
    assert "Upload attack ZIP" in plugins and "Manage attack types" not in plugins
    assert "upload-environment" not in plugins and "upload-task" not in plugins
    assert reviewer.request("/attack-catalog.js")[0] == 403
    assert "Manage attack types" in admin.request("/plugins.html")[1]
    assert "Machine availability" not in admin.request("/workspace")[1]

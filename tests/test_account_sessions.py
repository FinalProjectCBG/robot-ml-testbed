"""Exercise account expiry and revocation through independent website visits."""
import http.client
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager

import pytest

from test_account_access import account_site, demo_user, start_demo  # noqa: F401
from test_account_cognito import CONFIG, LabClient, provider  # noqa: F401
from test_account_decisions import account, decision, first_admin, operator, pending, review
from test_account_workspace import lab  # noqa: F401
from test_plugin_models import POLICY, upload


@contextmanager
def blocked_write(directory, client, path, body):
    # Simulate an operator command holding the same store's write lock.
    with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(directory / "demo.sqlite3")) as db:
        db.execute("BEGIN IMMEDIATE")
        response = pool.submit(client.request, path, body)
        time.sleep(0.2)
        assert not response.done()
        yield response


def expire_during_write(directory, now, client, path, body):
    for seconds in range(1200, 28800, 1200):
        now[0] = seconds
        assert client.request("/api/account")[0] == 200
    now[0] = 28799
    assert client.request("/api/session-time")[1]["remaining"] == 1
    with blocked_write(directory, client, path, body) as response:
        now[0] = 28801
    return response.result()[0]


@pytest.mark.parametrize("path", ["/api/admin/accounts", "/api/account", "/api/session-time", "/api/models"])
def test_private_read_waiting_for_the_store_cannot_outlive_the_visit(account_site, tmp_path, path):
    now = [0]
    admin = first_admin(account_site(offline_demo=True, clock=lambda: now[0]), tmp_path)
    with ThreadPoolExecutor(1) as pool, closing(sqlite3.connect(tmp_path / "demo.sqlite3")) as db:
        db.execute("BEGIN EXCLUSIVE")
        response = pool.submit(admin.request, path)
        time.sleep(0.2)
        assert not response.done()
        now[0] = 28801
    status, data = response.result()
    assert status == 401
    assert set(data) == {"error"}


def test_approval_waiting_for_the_store_cannot_outlive_the_admin_session(account_site, tmp_path):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    pending(base)
    status = expire_during_write(tmp_path, now, admin, "/api/admin/accounts", decision(account(admin)))
    fresh = demo_user(base, "alex")
    assert account(fresh)["status"] == "pending"
    assert [event["action"] for event in review(fresh)["history"]] == ["bootstrap"]
    assert status == 401


@pytest.mark.parametrize("path", ["/api/plugins/enable", "/api/admin/attack-types"])
def test_publication_waiting_for_the_store_cannot_outlive_the_admin_session(account_site, tmp_path, path):
    from test_plugin_simulators import preset

    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    if path == "/api/plugins/enable":
        status, preview = admin.request("/api/plugins/environment", preset(simulator="mock-sim"))
        assert status == 200
        body = {"digest": preview["digest"]}
    else:
        body = {"action": "create", "id": "lab-offset", "name": "Lab offset"}
    status = expire_during_write(tmp_path, now, admin, path, body)
    fresh = demo_user(base, "alex")
    assert "east" not in {item["id"] for item in fresh.request("/api/simulators")[1]["mock-sim"]}
    assert "lab-offset" not in fresh.request("/api/attack-types")[1]
    assert status == 401


def test_signup_waiting_for_the_store_cannot_outlive_the_applicant_session(account_site, tmp_path):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    maya = demo_user(base)
    status = expire_during_write(tmp_path, now, maya, "/api/request-access", {"reason": "Test a policy"})
    assert demo_user(base).request("/api/account")[1]["status"] == "applicant"
    assert status == 401


def test_catalog_lock_cannot_delay_publication_beyond_expiry(account_site, tmp_path):
    import fcntl
    import os

    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    body = {"action": "create", "id": "lab-offset", "name": "Lab offset"}
    folder = tmp_path / "demo-catalog"
    folder.mkdir(exist_ok=True)
    with ThreadPoolExecutor(1) as pool:
        lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            response = pool.submit(admin.request, "/api/admin/attack-types", body)
            time.sleep(0.2)
            assert not response.done()
            now[0] = 1801
        finally:
            os.close(lock)
    assert response.result()[0] == 401
    assert "lab-offset" not in demo_user(base, "alex").request("/api/attack-types")[1]


@contextmanager
def listener(directory):
    from testbed.account_ui import make_account_server

    with make_account_server(directory, port=0, offline_demo=True) as site:
        thread = threading.Thread(target=site.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{site.server_port}"
        finally:
            site.shutdown()
            thread.join()


def test_restored_store_cannot_transfer_an_admin_session_to_another_identity(account_site, tmp_path):
    replacement = tmp_path / "replacement"
    with listener(replacement) as site:
        demo_user(site, "jo")
        assert operator(replacement, "bootstrap", "jo").returncode == 0
        pending(site, "sam")
        approve = decision(account(demo_user(site, "jo"), "sam"))

    base = account_site(offline_demo=True)
    old = first_admin(base, tmp_path)
    (replacement / "demo.sqlite3").replace(tmp_path / "demo.sqlite3")
    assert old.request("/api/account")[0] == 401
    assert old.request("/api/admin/accounts")[0] == 401
    assert old.request("/api/admin/accounts", approve)[0] == 401
    assert account(demo_user(base, "jo"), "sam")["status"] == "pending"


def test_replacing_store_revokes_same_admin_and_cannot_transfer_an_approval(account_site, tmp_path):
    replacement = tmp_path / "replacement"
    with listener(replacement) as site:
        other = first_admin(site, replacement)
        pending(site, "sam")
        sam = account(other, "sam")

    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    another_visit = demo_user(base, "alex")
    pending(base)
    approve_maya = decision(account(admin))
    assert approve_maya["id"] == sam["id"]
    (replacement / "demo.sqlite3").replace(tmp_path / "demo.sqlite3")
    path = "/api/admin/accounts"
    assert admin.request(path, approve_maya)[0] == 401
    assert another_visit.request("/workspace")[0] == 401
    fresh = demo_user(base, "alex")
    assert fresh.request(path, approve_maya)[0] == 409
    assert account(fresh, "sam")["status"] == "pending"
    assert [event["action"] for event in review(fresh)["history"]] == ["bootstrap"]
    assert fresh.request(path, decision(account(fresh, "sam")))[0] == 200


def test_suspension_revokes_all_logins_and_reinstatement_requires_fresh_authentication(lab, account_site):
    base, admin, pending = lab
    path = "/api/admin/accounts"
    assert admin.request(path, decision(account(admin, "alex"), "suspend"))[0] == 409
    maya = demo_user(base)
    other = demo_user(account_site(offline_demo=True))
    assert upload(maya)[0] == 201
    suspend = decision(account(admin), "suspend", "Lab access on hold")
    assert maya.request(path, suspend)[0] == 403
    assert admin.request(path, suspend)[0] == 200
    assert admin.request(path, suspend)[0] == 409
    for old in (pending, maya, other):
        assert old.request("/api/account")[0] == 401
        assert old.request("/api/models")[0] == 401
    paused = demo_user(base)
    state = paused.request("/api/account")[1]
    assert state["status"] == "suspended" and "role" not in state
    assert suspend["note"] not in str(state)
    assert paused.request("/workspace")[0] == 403
    assert admin.request(path, decision(account(admin), "role", role="admin"))[0] == 409
    assert admin.request(path, decision(account(admin), "reinstate", "Review complete"))[0] == 200
    for old in (paused, maya, other):
        assert old.request("/workspace")[0] == 401
    fresh = demo_user(base)
    assert fresh.request("/api/session")[1]["role"] == "user"
    assert fresh.request("/api/models") == (200, [])
    reinstated, suspended, *_ = review(admin)["history"]
    assert reinstated["action"] == "reinstate" and reinstated["note"] == "Review complete"
    assert suspended["action"] == "suspend" and suspended["actor"] == "alex"


@pytest.fixture
def browser():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as playwright:
        try:
            chrome = playwright.chromium.launch(channel="chrome", args=["--disable-background-networking"])
        except sync.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        yield chrome, sync.expect
        chrome.close()


def sign_in(page, name="maya"):
    page.locator("#sign-in").click()
    page.locator("#demo-user").select_option(name)
    page.locator("#demo-continue").click()
    page.get_by_text(name + "@example.test", exact=True).wait_for()


def test_chrome_admin_can_audit_authenticator_actions_before_signup(account_site, tmp_path, browser):
    base = account_site(offline_demo=True)
    first_admin(base, tmp_path)
    demo_user(base, "maya")
    demo_user(base, "sam")
    assert operator(tmp_path, "lock-authenticator", "maya", "Lost device", verified=True).returncode == 0
    assert operator(tmp_path, "restore-authenticator", "maya", "Replacement verified", verified=True).returncode == 0
    chrome, expect = browser
    admin = chrome.new_page()
    admin.goto(base)
    sign_in(admin, "alex")
    admin.get_by_role("link", name="Manage accounts").click()
    expect(admin.locator("#count")).to_have_text("2 accounts · 0 pending")
    expect(admin.locator("#accounts")).not_to_contain_text("sam")
    admin.locator("#accounts button").filter(has_text="maya").click()
    expect(admin.locator("#state")).to_have_text("Applicant")
    expect(admin.locator("#decision")).not_to_be_visible()
    expect(admin.locator("#history strong")).to_have_text(["Authenticator restored", "Authenticator locked"])
    expect(admin.locator("#history")).to_contain_text("Lost device")
    expect(admin.locator("#history")).to_contain_text("Replacement verified")
    expect(admin.locator("#history")).to_contain_text("Operator")


def test_chrome_admin_suspends_and_reinstates_a_workspace_visitor(lab, browser):
    base, _, _ = lab
    chrome, expect = browser
    admin, maya = chrome.new_page(), chrome.new_page()
    for page in (admin, maya):
        page.set_default_timeout(5000)
        page.goto(base)
    sign_in(admin, "alex")
    admin.get_by_role("link", name="Manage accounts").click()
    admin.locator("#accounts button").filter(has_text="maya").click()
    sign_in(maya)
    maya.get_by_role("link", name="Open Workspace").click()
    expect(maya.locator("#workspace")).to_be_visible()
    admin.locator("#note").fill("Check course enrolment")
    admin.get_by_role("button", name="Suspend access").click()
    expect(admin.locator("#state")).to_have_text("Suspended")
    expect(admin.locator("#history")).to_contain_text("Access suspended")
    # Revocation clears the open page even if Maya does not click anything.
    expect(maya.locator("#sign-in")).to_be_visible(timeout=8000)
    assert maya.request.post(base + "/api/new-run", data={}, headers={"Origin": base}).status == 401
    sign_in(maya)
    expect(maya.locator("#title")).to_have_text("Access suspended")
    expect(maya.locator("#account-actions")).not_to_be_visible()
    admin.locator("#note").fill("Enrolment verified")
    admin.get_by_role("button", name="Reinstate access").click()
    expect(admin.locator("#state")).to_have_text("User")
    expect(admin.locator("#history")).to_contain_text("Access reinstated")
    expect(maya.locator("#sign-in")).to_be_visible(timeout=8000)
    assert maya.request.get(base + "/workspace").status == 401
    sign_in(maya)
    expect(maya.get_by_role("link", name="Open Workspace")).to_be_visible()


def test_changed_verified_email_needs_review_and_a_recreated_subject_must_reapply(account_site, provider, tmp_path):
    base = account_site(cognito=CONFIG)
    admin, maya = LabClient(base), LabClient(base)
    alex = {"sub": "alex", "cognito:username": "alex", "email": "alex@example.test"}
    assert admin.request(provider(admin, **alex))[0] == 303
    assert operator(tmp_path, "bootstrap", hosted=True).returncode == 0
    assert maya.request(provider(maya))[0] == 303
    maya.request("/api/account")
    assert maya.request("/api/request-access", {"reason": "Compare controllers"})[0] == 201
    time.sleep(1)  # Provider auth_time has whole-second precision.
    assert admin.request(provider(admin, **alex))[0] == 303
    admin.request("/api/account")
    path = "/api/admin/accounts"
    assert admin.request(path, decision(account(admin)))[0] == 200
    time.sleep(1)
    assert maya.request(provider(maya))[0] == 303
    assert maya.request("/workspace")[0] == 200
    changed = LabClient(base)
    address = "new@example.test"
    assert changed.request(provider(changed, email=address))[0] == 303
    assert changed.request("/api/account")[1]["status"] == "suspended"
    assert changed.request("/workspace")[0] == 403
    assert maya.request("/workspace")[0] == 401
    row = account(admin)
    assert row["email"] == address and row["status"] == "suspended"
    event = review(admin)["history"][0]
    assert event["action"] == "email-change" and event["actor"] == "maya"
    assert operator(tmp_path, "lock-authenticator", "stable-id", hosted=True, verified=True).returncode == 0
    assert operator(tmp_path, "restore-authenticator", "stable-id", hosted=True, verified=True).returncode == 0
    assert account(admin)["status"] == "suspended"
    assert admin.request(path, decision(account(admin), "reinstate"))[0] == 200
    assert changed.request("/workspace")[0] == 401
    time.sleep(1)
    assert changed.request(provider(changed, email=address))[0] == 303
    assert changed.request("/workspace")[0] == 200
    replacement = LabClient(base)
    assert replacement.request(provider(replacement, email=address, sub="new"))[0] == 303
    assert replacement.request("/api/account")[1]["status"] == "applicant"
    assert replacement.request("/workspace")[0] == 403


def test_inactive_visits_expire_independently_of_passive_polls_and_the_eight_hour_limit(account_site):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    idle, active = demo_user(base), demo_user(base)
    now[0] = 1500
    assert idle.request("/api/session-time") == (200, {"remaining": 300, "limit": "idle"})
    assert active.request("/api/session-time", {}) == (200, {"remaining": 1800, "limit": "idle"})
    now[0] = 1800
    assert idle.request("/api/account")[0] == 401
    assert idle.request("/api/session-time", {})[0] == 401
    assert active.request("/api/account")[0] == 200
    for seconds in range(3000, 28800, 1200):
        now[0] = seconds
        assert active.request("/api/account")[0] == 200
    now[0] = 28560
    assert active.request("/api/session-time") == (200, {"remaining": 240, "limit": "maximum"})
    assert active.request("/api/session-time", {}) == (200, {"remaining": 240, "limit": "maximum"})
    now[0] = 28800
    assert active.request("/api/account")[0] == 401


def test_chrome_warns_before_each_deadline_and_clears_workspace_without_a_click(account_site, tmp_path, browser):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    first_admin(base, tmp_path)
    chrome, expect = browser
    alex = chrome.new_page()
    alex.goto(base)
    sign_in(alex, "alex")
    alex.get_by_role("link", name="Open Workspace").click()
    expect(alex.locator("#workspace")).to_be_visible()
    banner = alex.locator("#session-warning")
    expect(banner).not_to_be_visible()
    now[0] = 1560
    expect(banner).to_contain_text("4 minutes", timeout=8000)
    alex.get_by_role("button", name="Stay signed in").click()
    expect(banner).not_to_be_visible()
    for seconds in range(2400, 28800, 1200):
        now[0] = seconds
        assert alex.request.get(base + "/api/account").status == 200
    now[0] = 28560
    expect(banner).to_contain_text("eight-hour", timeout=8000)
    expect(alex.locator("#stay-signed-in")).not_to_be_visible()
    now[0] = 28800
    expect(alex.locator("#sign-in")).to_be_visible(timeout=8000)
    assert alex.request.get(base + "/workspace").status == 401


def proposal(user):
    status, model = upload(user)
    assert status == 201
    status, review = user.request("/api/propose", {"model": model["id"], "attack": "sensor-offset"})
    assert status == 200
    return {"id": review["id"], "digest": review["digest"]}


def leave_unfinished_uploads(tmp_path):
    # Account history owns successful uploads. Simulate interrupted writes to
    # keep testing the separate cleanup of temporary files in each visit.
    assert not list(tmp_path.rglob("*.npz"))
    for visit in tmp_path.glob("sessions/demo-visits-*/*"):
        if visit.is_dir():
            (visit / "unfinished.npz").write_bytes(b"partial upload")


def test_sign_out_discards_the_temporary_upload_and_draft_but_keeps_another_visit(lab, tmp_path):
    base, _, _ = lab
    maya, other = demo_user(base), demo_user(base)
    cookie = maya.cookie
    draft = proposal(maya)
    other_draft = proposal(other)
    leave_unfinished_uploads(tmp_path)
    assert len(list(tmp_path.rglob("*.npz"))) == 2
    assert maya.request("/api/end-session", {})[0] == 200
    assert maya.request("/api/approve", draft, Cookie=cookie)[0] == 401
    assert len(list(tmp_path.rglob("*.npz"))) == 1
    assert other.request("/api/approve", other_draft)[0] == 503
    assert demo_user(base).request("/api/approve", draft)[0] == 409


def test_sign_out_revokes_private_work_even_when_the_store_is_offline(account_site, tmp_path):
    admin = first_admin(account_site(offline_demo=True), tmp_path)
    proposal(admin)
    cookie = admin.cookie
    store = tmp_path / "demo.sqlite3"
    offline = store.rename(tmp_path / "offline.sqlite3")
    try:
        status, _ = admin.request("/api/end-session", {})
    finally:
        offline.rename(store)
    assert admin.request("/api/models", Cookie=cookie)[0] == 401
    assert not list(tmp_path.rglob("*.npz"))
    # The listener may already have revoked this visit during its background sweep.
    assert status in (200, 401)


def test_closing_a_listener_ends_only_its_own_visits(account_site, tmp_path):
    base = account_site(offline_demo=True)
    live = first_admin(base, tmp_path)
    status, model = upload(live)
    assert status == 201
    with listener(tmp_path) as other:
        closing_admin = demo_user(other, "alex")
        assert upload(closing_admin)[0] == 201
        leave_unfinished_uploads(tmp_path)
        assert len(list(tmp_path.rglob("*.npz"))) == 2
    assert len(list(tmp_path.rglob("*.npz"))) == 1
    assert live.request("/api/models") == (200, [model])
    assert live.request("/api/propose", {"model": model["id"], "attack": "sensor-offset"})[0] == 200


def test_restart_reclaims_abandoned_uploads_and_keeps_live_visits_and_shared_data(start_demo, tmp_path):
    # start_demo terminates the previous process without normal shutdown.
    base = start_demo()
    admin = first_admin(base, tmp_path)
    assert upload(admin)[0] == 201
    edit = {"action": "create", "id": "lab-offset", "name": "Lab offset"}
    assert admin.request("/api/admin/attack-types", edit)[0] == 200
    unrelated = tmp_path / "sessions" / "notes"
    unrelated.write_text("keep")
    with listener(tmp_path) as live:
        visitor = demo_user(live, "alex")
        status, model = upload(visitor)
        leave_unfinished_uploads(tmp_path)
        assert status == 201 and len(list(tmp_path.rglob("*.npz"))) == 2
        fresh = demo_user(start_demo(), "alex")
        assert len(list(tmp_path.rglob("*.npz"))) == 1
        assert visitor.request("/api/propose", {"model": model["id"], "attack": "sensor-offset"})[0] == 200
        assert fresh.request("/api/models") == (200, [])
        assert review(fresh)["history"][0]["action"] == "bootstrap"
        assert fresh.request("/api/attack-types")[1]["lab-offset"] == "Lab offset"
        assert unrelated.read_text() == "keep"


def test_restart_preserves_unowned_directories_and_never_follows_links(account_site, tmp_path):
    directory = tmp_path / "sessions"
    lookalike = directory / ("demo-visits-" + "1" * 32)
    lookalike.mkdir(parents=True)
    marker = lookalike / "operator-notes"
    marker.write_text("keep")
    link = directory / ("demo-visits-" + "2" * 32)
    link.symlink_to(lookalike, target_is_directory=True)
    base = account_site(offline_demo=True)
    assert first_admin(base, tmp_path).request("/workspace")[0] == 200
    assert marker.read_text() == "keep" and link.is_symlink()


@pytest.mark.parametrize("child", ["", "sessions", "demo.sqlite3", "demo-catalog"])
def test_listener_refuses_linked_private_state(tmp_path, child):
    state = tmp_path / "state"
    outside = tmp_path / "outside"
    if child:
        state.mkdir()
    if child == "demo.sqlite3":
        outside.touch()
    else:
        outside.mkdir()
    (state / child).symlink_to(outside)
    with pytest.raises((OSError, ValueError)):
        with listener(state):
            pytest.fail("Started with linked private state")


def test_role_change_clears_files_across_servers_even_with_a_stalled_upload(lab, tmp_path, account_site):
    base, admin, _ = lab
    maya = demo_user(base)
    other = demo_user(account_site(offline_demo=True))
    draft = proposal(maya)
    assert upload(other)[0] == 201
    data = POLICY.read_bytes()
    conn = http.client.HTTPConnection(base.split("://")[1], timeout=5)
    try:
        conn.request("POST", "/api/models", data[:1], {"Origin": base, "Cookie": maya.cookie,
                     "Content-Type": "application/octet-stream", "X-Model-Name": "extra.npz",
                     "X-CSRF-Token": maya.csrf, "Content-Length": str(len(data))})
        time.sleep(0.1)
        change = decision(account(admin), "role", role="moderator")
        assert admin.request("/api/admin/accounts", change)[0] == 200
        deadline = time.monotonic() + 2
        while list(tmp_path.rglob("*.npz")) and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not list(tmp_path.rglob("*.npz"))
        conn.send(data[1:])
        assert conn.getresponse().status == 401
    finally:
        conn.close()
    assert other.request("/api/models")[0] == 401
    assert maya.request("/api/approve", draft)[0] == 401
    assert demo_user(base).request("/api/models") == (200, [])


def test_abandoned_workspace_expires_and_cleans_uploads_without_another_request(account_site, tmp_path):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    alex = first_admin(base, tmp_path)
    draft = proposal(alex)
    leave_unfinished_uploads(tmp_path)
    assert list(tmp_path.rglob("*.npz"))
    now[0] = 1800
    deadline = time.monotonic() + 2
    while list(tmp_path.rglob("*.npz")) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not list(tmp_path.rglob("*.npz"))
    assert alex.request("/api/approve", draft)[0] == 401
    assert demo_user(base, "alex").request("/api/approve", draft)[0] == 409


class StalledWorker:
    """A loopback-only worker that never executes model or plugin code."""
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, summary, cancel):
        self.cancel = cancel
        self.started.set()
        self.release.wait(10)  # Deliberately ignore cancellation until the test allows completion.


def test_sign_out_cancels_work_while_publication_waits_for_the_store(account_site, tmp_path):
    worker = StalledWorker()
    base = account_site(offline_demo=True, demo_worker=worker)
    admin = first_admin(base, tmp_path)
    assert admin.request("/api/approve", proposal(admin))[0] == 202
    try:
        assert worker.started.wait(2)
        body = {"action": "create", "id": "lab-offset", "name": "Lab offset"}
        with blocked_write(tmp_path, admin, "/api/admin/attack-types", body) as response:
            assert admin.request("/api/end-session", {})[0] == 200
            assert worker.cancel.is_set() and not response.done()
        assert response.result()[0] == 401
        assert "lab-offset" not in demo_user(base, "alex").request("/api/attack-types")[1]
    finally:
        worker.release.set()


def test_sign_out_cancels_unfinished_work_and_blocks_links_even_if_the_worker_ignores_it(account_site, tmp_path):
    worker = StalledWorker()
    with pytest.raises(ValueError):
        account_site(cognito=CONFIG, demo_worker=worker)
    base = account_site(offline_demo=True, demo_worker=worker)
    alex = first_admin(base, tmp_path)
    draft = proposal(alex)
    path = "/api/runs/" + draft["id"]
    assert not worker.started.is_set()
    assert alex.request("/api/approve", draft)[0] == 202
    try:
        assert worker.started.wait(2)
        cookie = alex.cookie
        assert alex.request(path)[1]["status"] == "running"
        assert demo_user(base, "alex").request(path)[0] == 404
        assert alex.request("/api/end-session", {})[0] == 200
        assert worker.cancel.is_set()
        for suffix in ("", "/1/report", "/1/replay", "/1/log-0"):
            assert alex.request(path + suffix, Cookie=cookie)[0] == 401
        assert not list(tmp_path.rglob("*.npz"))
    finally:
        worker.release.set()
    assert demo_user(base, "alex").request(path)[0] == 404


def test_active_worker_prevents_idle_expiry_but_is_cancelled_at_eight_hours_without_polling(account_site, tmp_path):
    now, worker = [0], StalledWorker()
    base = account_site(offline_demo=True, clock=lambda: now[0], demo_worker=worker)
    alex = first_admin(base, tmp_path)
    draft = proposal(alex)
    path = "/api/runs/" + draft["id"]
    assert alex.request("/api/approve", draft)[0] == 202
    try:
        assert worker.started.wait(2)
        now[0] = 7200
        assert alex.request(path)[0] == 200
        assert not worker.cancel.is_set()
        now[0] = 28560
        assert alex.request("/api/session-time") == (200, {"remaining": 240, "limit": "maximum"})
        now[0] = 28800
        assert worker.cancel.wait(2)
        assert alex.request(path)[0] == 401
    finally:
        worker.release.set()


def test_a_stalled_signup_cannot_submit_after_sign_out_or_an_authenticator_reset(account_site, tmp_path):
    base = account_site(offline_demo=True)
    for action in ("sign-out", "reset"):
        maya = demo_user(base)
        data = b'{"reason":"Earlier visit"}'
        conn = http.client.HTTPConnection(base.split("://")[1], timeout=5)
        try:
            conn.request("POST", "/api/request-access", data[:1], {"Origin": base, "Cookie": maya.cookie,
                         "Content-Type": "application/json", "X-CSRF-Token": maya.csrf,
                         "Content-Length": str(len(data))})
            time.sleep(0.1)
            if action == "sign-out":
                assert maya.request("/api/end-session", {})[0] == 200
            else:
                for command in ("lock-authenticator", "restore-authenticator"):
                    assert operator(tmp_path, command, "maya", verified=True).returncode == 0
            conn.send(data[1:])
            assert conn.getresponse().status == 401
        finally:
            conn.close()
        assert demo_user(base).request("/api/account")[1]["status"] == "applicant"


def test_session_renewal_needs_current_proof_and_a_completed_request_before_expiry(account_site):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    maya, other = demo_user(base), demo_user(base)
    timing = "/api/session-time"
    now[0] = 1750
    assert maya.request(timing, {}, **{"X-CSRF-Token": other.csrf})[0] == 403
    assert maya.request(timing, {"remaining": 9999})[0] == 400
    assert maya.request(timing)[1]["remaining"] == 50
    conn = http.client.HTTPConnection(base.split("://")[1], timeout=5)
    try:
        conn.request("POST", timing, b"{", {"Origin": base, "Cookie": maya.cookie,
                     "Content-Type": "application/json", "X-CSRF-Token": maya.csrf, "Content-Length": "2"})
        time.sleep(0.1)
        now[0] = 1800
        conn.send(b"}")
        assert conn.getresponse().status == 401
    finally:
        conn.close()
    assert maya.request("/api/account")[0] == 401


def test_chrome_sign_in_works_without_cross_tab_notifications(lab, browser):
    base, _, _ = lab
    chrome, expect = browser
    tab = chrome.new_page()
    tab.add_init_script("delete window.BroadcastChannel")
    tab.goto(base)
    expect(tab.locator("#sign-in")).to_be_visible()
    sign_in(tab)
    expect(tab.locator("#username")).to_have_text("maya")


@pytest.mark.parametrize("wait_for_sign_out", [False, True])
def test_chrome_discards_private_work_when_another_tab_replaces_the_login(lab, browser, wait_for_sign_out):
    base, _, _ = lab
    chrome, expect = browser
    tab = chrome.new_context().new_page()
    tab.goto(base)
    sign_in(tab)
    tab.get_by_role("link", name="Open Workspace").click()
    expect(tab.locator("#workspace")).to_be_visible()
    other = tab.context.new_page()
    other.goto(base)
    expect(other.locator("#username")).to_have_text("maya")
    other.locator("#sign-out").click()
    if wait_for_sign_out:
        # An in-flight Workspace request can return 401 before the next login.
        expect(tab.locator("#sign-in")).to_be_visible(timeout=8000)
    sign_in(other, "alex")
    expect(tab.locator("#username")).to_have_text("alex", timeout=8000)
    expect(tab.locator("#workspace")).not_to_be_visible()


@pytest.mark.parametrize("submitted", [True, False])
def test_chrome_another_login_cannot_inherit_an_applicants_reason(account_site, tmp_path, browser, submitted):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    chrome, expect = browser
    context = chrome.new_context()
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/")
                  else route.abort())
    first, other = context.new_page(), context.new_page()
    first.goto(base)
    sign_in(first)
    first.locator("#reason").fill("Private Maya project")
    if submitted:
        first.locator("#request-access").click()
        expect(first.locator("#check-status")).to_be_visible()
    other.goto(base)
    other.locator("#sign-out").click()
    sign_in(other, "sam")
    first.locator("#check-status" if submitted else "#request-access").click()
    expect(first.locator("#username")).to_have_text("sam", timeout=2000)
    expect(first.locator("#reason")).to_be_visible()
    expect(first.locator("#reason")).to_have_value("", timeout=1000)
    assert demo_user(base, "sam").request("/api/account")[1]["status"] == "applicant"
    first.locator("#reason").fill("Sam's own project")
    first.locator("#request-access").click()
    expect(first.locator("#check-status")).to_be_visible()
    assert account(admin, "sam")["reason"] == "Sam's own project"
    context.close()

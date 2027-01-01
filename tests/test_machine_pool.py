"""Private machine pool through the account website and the worker protocol."""
from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin
from test_account_workspace import lab  # noqa: F401
from test_plugin_sessions import Client


ADMIN = "/api/admin/pool"
ENROLL = "/api/worker/enroll"
CHECK_IN = "/api/worker/check-in"


def test_only_admins_can_inspect_the_pool_or_issue_codes(lab):
    base, admin, waiting = lab
    issue = {"action": "issue", "name": "Bench 1"}
    for visitor, expected in [(Client(base), 401), (waiting, 403), (demo_user(base), 403)]:
        for path, body in [(ADMIN, None), (ADMIN, issue), ("/admin/pool", None),
                           ("/admin/pool.js", None), ("/admin/pool.css", None)]:
            assert visitor.request(path, body, **{"X-Role": "admin"})[0] == expected
    assert admin.request(ADMIN, issue, **{"X-CSRF-Token": ""})[0] == 403
    assert admin.request(ADMIN, issue, Origin="null")[0] == 403
    assert admin.request("/api/admin/accounts", decision(account(admin), "role", role="moderator"))[0] == 200
    moderator = demo_user(base)
    assert moderator.request(ADMIN)[0] == moderator.request(ADMIN, issue)[0] == 403
    assert moderator.request("/admin/pool")[0] == 403
    assert admin.request(ADMIN) == (200, [])
    status, receipt = admin.request(ADMIN, issue)
    assert status == 201 and receipt["expires_in"] == 600
    assert len(receipt["code"]) >= 32
    assert admin.headers["Cache-Control"] == "no-store"
    assert admin.request(ADMIN) == (200, [])


def issue_code(admin, name="Bench 1"):
    status, receipt = admin.request(ADMIN, {"action": "issue", "name": name})
    assert status == 201
    return receipt["code"]


def test_codes_enroll_one_linux_worker_once_for_ten_minutes(account_site, tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    ticket = {"code": issue_code(admin), "platform": "linux"}
    client = Client(base)
    now[0] = 600
    assert client.request(ENROLL, ticket)[0] == 401
    ticket["code"] = issue_code(admin)
    assert admin.request(ENROLL, ticket)[0] == 403
    assert client.request(ENROLL, dict(ticket, platform="windows"))[0] == 400
    assert client.request(ENROLL, dict(ticket, name="Elsewhere"))[0] == 400
    now[0] += 599

    def redeem(_):
        return Client(base).request(ENROLL, ticket)

    with ThreadPoolExecutor(2) as threads:
        results = sorted(threads.map(redeem, range(2)))
    assert [status for status, _ in results] == [201, 401]
    identity = results[0][1]
    assert len(identity["token"]) >= 32
    assert identity["token"] not in (identity["id"], ticket["code"])
    assert client.request(ENROLL, ticket)[0] == 401
    assert client.request(ADMIN, Authorization="Bearer " + identity["token"])[0] == 401
    worker, = admin.request(ADMIN)[1]
    assert worker["name"] == "Bench 1" and worker["id"] == identity["id"]
    assert not worker["ready"] and not worker["eligible"]
    assert worker["limits"]["executors"] == 3 and worker["limits"]["cache_gib"] == 50
    stored = b"".join(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    for raw in (identity["token"], ticket["code"]):
        assert raw not in str(worker)
        assert raw.encode() not in stored


def test_unused_code_expires_even_when_issuer_regains_admin_role(lab):
    base, admin, _ = lab
    path = "/api/admin/accounts"
    assert admin.request(path, decision(account(admin), "role", role="admin"))[0] == 200
    other = demo_user(base)
    ticket = {"code": issue_code(admin), "platform": "linux"}
    for role in ("user", "admin"):
        assert other.request(path, decision(account(other, "alex"), "role", role=role))[0] == 200
    assert Client(base).request(ENROLL, ticket)[0] == 401
    assert other.request(ADMIN) == (200, [])


def enroll(base, admin, name="Bench 1"):
    status, identity = Client(base).request(ENROLL, {"code": issue_code(admin, name), "platform": "linux"})
    assert status == 201
    return identity


def report(**changes):
    return dict({"cpu": 8, "ram_mib": 16384, "gpu_mib": [4096, 8192], "adapters": ["numpy-mlp"],
                 "simulators": ["grid"], "busy": 0, "isolation": True, "offline": True, "clean": False},
                **changes)


def check_in(base, identity, **changes):
    return Client(base).request(CHECK_IN, report(**changes), Authorization="Bearer " + identity["token"])


def test_restart_expires_unused_code_but_preserves_enrolled_worker(lab, account_site):
    base, admin, _ = lab
    identity = enroll(base, admin)
    assert check_in(base, identity, clean=True)[1]["ready"]
    ticket = {"code": issue_code(admin, "Bench 2"), "platform": "linux"}

    restarted = account_site(offline_demo=True)
    assert Client(restarted).request(ENROLL, ticket)[0] == 401
    assert check_in(restarted, identity)[1]["cleanup_required"]
    assert check_in(restarted, identity, clean=True, fresh=True)[1]["ready"]


def test_authenticated_check_in_requires_both_checks_and_valid_capacity(lab):
    base, admin, _ = lab
    first = enroll(base, admin)
    second = enroll(base, admin, "Bench 2")
    assert admin.request(CHECK_IN, report())[0] == 403
    for invalid in ("", "wrong", first["id"], admin.csrf):
        assert check_in(base, {"token": invalid})[0] == 401
    for bad in ({"cpu": True}, {"gpu_mib": [-1]}, {"ram_mib": 0}, {"adapters": ["../private"]},
                {"simulators": 2}, {"isolation": "yes"}, {"offline": 1}, {"busy": -1}, {"prompt": "private"}):
        assert check_in(base, first, **bad)[0] == 400
    for checks in ({"isolation": False}, {"offline": False}):
        status, reply = check_in(base, first, **checks)
        assert status == 200 and not reply["ready"]
        failed = admin.request(ADMIN)[1][0]
        assert failed["health"] == "failed" and not failed["eligible"]
    status, reply = check_in(base, first)
    assert status == 200 and reply["interval"] == 10 and reply["ready"]
    assert set(reply) == {"ready", "cleanup_required", "interval", "limits"}
    assert not check_in(base, second, busy=3)[1]["ready"]
    active, busy = admin.request(ADMIN)[1]
    assert active["ready"] and active["report"]["gpu_mib"] == [4096, 8192]
    assert busy["eligible"] and not busy["ready"] and busy["report"]["busy"] == 3
    assert busy["report"]["adapters"] == ["numpy-mlp"]
    assert busy["report"]["simulators"] == ["grid"]
    assert not check_in(base, first, offline=False)[1]["ready"]


def test_offline_and_restart_keep_capacity_quarantined_until_cleanup(account_site, tmp_path):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    worker = enroll(base, admin)
    assert check_in(base, worker, busy=1)[1]["ready"]
    now[0] = 59
    assert admin.request(ADMIN)[1][0]["ready"]
    now[0] = 60
    offline, = admin.request(ADMIN)[1]
    assert offline["health"] == "offline" and not offline["ready"] and offline["eligible"]
    assert offline["cleanup_required"]
    for _ in range(2):
        recovering = check_in(base, worker)[1]
        assert recovering["cleanup_required"] and not recovering["ready"]
    assert check_in(base, worker, busy=1, clean=True)[0] == 400
    assert check_in(base, worker, clean=True, fresh=True)[1]["ready"]

    restarted = account_site(offline_demo=True, clock=lambda: now[0])
    saved, = demo_user(restarted, "alex").request(ADMIN)[1]
    assert saved["id"] == worker["id"] and saved["report"]["cpu"] == 8
    assert saved["cleanup_required"] and not saved["ready"]
    assert not check_in(restarted, worker)[1]["ready"]
    assert check_in(restarted, worker, clean=True, fresh=True)[1]["ready"]


def manage(admin, worker, action, **changes):
    return admin.request(ADMIN, {"action": action, "id": worker["id"], **changes})[0]


def test_reduced_limits_pause_and_drain_preserve_busy_executors(lab):
    base, admin, _ = lab
    worker = enroll(base, admin)
    assert check_in(base, worker, busy=2)[1]["ready"]
    limits = {"executors": 1, "cpu": 4, "ram_mib": 8000, "gpus": 0, "cache_gib": 20, "downloads": 2}
    for bad in ({"cpu": 9}, {"ram_mib": 20000}, {"gpus": 3}, {"executors": False}, {"cache_gib": -1},
                {"downloads": 0}, {"force": True}):
        assert manage(admin, worker, "limits", limits=dict(limits, **bad)) == 400
    assert manage(admin, worker, "limits", limits=limits) == 200
    reduced, = admin.request(ADMIN)[1]
    assert reduced["report"]["busy"] == 2 and not reduced["ready"] and reduced["eligible"]
    assert check_in(base, worker, busy=1)[1]["limits"] == limits
    assert manage(admin, worker, "pause") == 200
    assert not check_in(base, worker)[1]["ready"]
    assert manage(admin, worker, "resume") == 200
    assert check_in(base, worker)[1]["ready"]
    assert manage(admin, worker, "remove") == 409
    assert manage(admin, worker, "drain") == 200
    assert not check_in(base, worker, busy=1)[1]["ready"]
    assert not admin.request(ADMIN)[1][0]["eligible"]
    assert manage(admin, worker, "remove") == 409
    assert not check_in(base, worker, clean=True)[1]["ready"]
    assert manage(admin, worker, "remove") == 200
    assert check_in(base, worker)[0] == 401
    assert admin.request(ADMIN) == (200, [])


def test_revocation_survives_restart_and_requires_operator_cleanup(account_site, tmp_path):
    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    worker = enroll(base, admin)
    assert check_in(base, worker, busy=1)[0] == 200
    assert manage(admin, worker, "clean") == 409
    assert manage(admin, worker, "revoke") == 200
    assert check_in(base, worker, clean=True)[0] == 401
    assert manage(admin, worker, "resume") == 409
    assert manage(admin, worker, "remove") == 409
    restarted = account_site(offline_demo=True)
    admin = demo_user(restarted, "alex")
    revoked, = admin.request(ADMIN)[1]
    assert revoked["mode"] == "revoked" and revoked["cleanup_required"]
    assert not revoked["eligible"] and not revoked["ready"]
    assert check_in(restarted, worker)[0] == 401
    assert manage(admin, worker, "remove") == 409
    assert manage(admin, worker, "clean") == 200
    assert manage(admin, worker, "remove") == 200
    replacement = enroll(restarted, admin)
    assert replacement["id"] != worker["id"]
    assert check_in(restarted, worker)[0] == 401


def test_admin_enrolls_and_manages_a_machine_in_chrome(lab):
    import pytest

    sync = pytest.importorskip("playwright.sync_api")
    base, admin, _ = lab
    with sync.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync.Error as error:
            pytest.skip(f"Google Chrome unavailable: {error}")
        try:
            page = browser.new_page(viewport={"width": 380, "height": 770})
            page.set_default_timeout(3000)
            page.goto(base)
            page.locator("#sign-in").click()
            page.locator("#demo-user").select_option("alex")
            page.locator("#demo-continue").click()
            page.get_by_role("link", name="Machine pool").click()
            page.get_by_label("Machine name").fill("Bench 1")
            page.get_by_role("button", name="Issue code").click()
            code = page.get_by_label("Enrollment code").input_value()
            assert len(code) >= 32
            status, worker = Client(base).request(ENROLL, {"code": code, "platform": "linux"})
            assert status == 201
            assert check_in(base, worker, busy=2)[0] == 200
            page.get_by_role("button", name="Refresh").click()
            sync.expect(page.get_by_role("heading", name="Bench 1")).to_be_visible()
            sync.expect(page.get_by_text("2 of 3 executors in use")).to_be_visible()
            sync.expect(page.get_by_label("Enrollment code")).to_be_hidden()
            page.get_by_label("Executors", exact=True).fill("1")
            page.get_by_role("button", name="Save limits").click()
            sync.expect(page.get_by_text("2 of 1 executors in use")).to_be_visible()
            page.get_by_role("button", name="Pause", exact=True).click()
            sync.expect(page.get_by_role("button", name="Resume")).to_be_visible()
            assert admin.request(ADMIN)[1][0]["mode"] == "paused"
            page.get_by_role("button", name="Drain").click()
            sync.expect(page.get_by_role("button", name="Remove")).to_be_disabled()
            assert check_in(base, worker, clean=True)[0] == 200
            page.get_by_role("button", name="Refresh").click()
            sync.expect(page.get_by_role("button", name="Remove")).to_be_enabled()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            page.on("dialog", lambda dialog: dialog.accept())
            page.get_by_role("button", name="Remove").click()
            sync.expect(page.get_by_text("No machines enrolled.")).to_be_visible()
            assert admin.request(ADMIN)[1] == []
        finally:
            browser.close()


def test_worker_client_keeps_its_identity_in_memory_and_rejects_insecure_origins(lab):
    import pytest
    from testbed.worker_client import WorkerClient, WorkerError

    base, admin, _ = lab
    for origin in ("http://lab.invalid", "https://a@lab.invalid", "https://lab.invalid/path",
                   "https://lab.invalid?callback=other", "http://127.0.0.1.example.test:80"):
        with pytest.raises(ValueError):
            WorkerClient(origin)
    identity = enroll(base, admin)
    worker = WorkerClient(base, identity["token"])
    assert worker.check_in(report())["ready"]
    assert identity["token"] not in repr(worker)
    assert manage(admin, identity, "revoke") == 200
    with pytest.raises(WorkerError) as failure:
        worker.check_in(report())
    assert failure.value.status == 401
    assert identity["token"] not in str(failure.value)


def test_worker_client_enrollment_is_linux_only(lab):
    import sys
    import pytest
    from testbed.worker_client import WorkerClient

    base, admin, _ = lab
    worker = WorkerClient(base)
    code = issue_code(admin)
    if sys.platform == "linux":
        identity = worker.enroll(code)
        assert isinstance(identity, str)
        assert worker.check_in(report())["ready"]
        assert admin.request(ADMIN)[1][0]["id"] == identity
    else:
        with pytest.raises(RuntimeError, match="Linux"):
            worker.enroll(code)
        assert admin.request(ADMIN) == (200, [])


from test_account_cognito import CONFIG, LabClient, provider  # noqa: F401


def test_hosted_and_offline_workers_and_enrollment_codes_are_separate(account_site, tmp_path, provider):
    import time
    from test_account_decisions import operator

    demo = account_site(offline_demo=True)
    offline_admin = first_admin(demo, tmp_path)
    hosted = account_site(cognito=CONFIG)
    admin = LabClient(hosted)
    identity = {"sub": "verified-alex", "cognito:username": "alex", "email": "alex@example.test"}
    assert admin.request(provider(admin, **identity))[0] == 303
    assert operator(tmp_path, "bootstrap", "verified-alex", hosted=True).returncode == 0
    time.sleep(1)
    assert admin.request(provider(admin, **identity))[0] == 303
    assert admin.request("/api/account")[1]["role"] == "admin"
    worker = LabClient(hosted)
    demo_ticket = {"platform": "linux", "code": issue_code(offline_admin)}
    assert worker.request(ENROLL, demo_ticket)[0] == 401
    demo_worker = Client(demo).request(ENROLL, demo_ticket)[1]
    assert worker.request(CHECK_IN, report(), Authorization="Bearer " + demo_worker["token"])[0] == 401
    lab_ticket = {"platform": "linux", "code": issue_code(admin)}
    assert Client(demo).request(ENROLL, lab_ticket)[0] == 401
    assert Client(hosted).request(ENROLL, lab_ticket)[0] == 403
    assert worker.request(ENROLL, lab_ticket, Origin="null")[0] == 403
    status, enrolled = worker.request(ENROLL, lab_ticket)
    assert status == 201
    auth = {"Authorization": "Bearer " + enrolled["token"]}
    assert worker.request(CHECK_IN, dict(report(), fixture=True), **auth)[0] == 400
    assert worker.request(CHECK_IN, report(offline=False), **auth)[1]["ready"] is False
    assert admin.request(CHECK_IN, report(), **auth)[0] == 403
    assert check_in(demo, enrolled)[0] == 401


def test_replacing_a_code_invalidates_the_older_code_and_prevents_name_reuse(lab):
    base, admin, _ = lab
    client = Client(base)
    old = issue_code(admin)
    replacement = issue_code(admin, "BENCH 1")
    assert client.request(ENROLL, {"platform": "linux", "code": old})[0] == 401
    assert client.request(ENROLL, {"platform": "linux", "code": replacement})[0] == 201
    assert admin.request(ADMIN, {"action": "issue", "name": "Bench 1"})[0] == 409


def test_drain_needs_a_new_cleanup_confirmation_even_if_previously_idle(lab):
    base, admin, _ = lab
    worker = enroll(base, admin)
    assert check_in(base, worker, clean=True)[1]["ready"]
    assert manage(admin, worker, "drain") == 200
    assert manage(admin, worker, "remove") == 409
    assert check_in(base, worker, clean=True)[0] == 200
    assert manage(admin, worker, "remove") == 200

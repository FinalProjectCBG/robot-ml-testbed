"""Shared Workspace through public account and worker HTTP requests."""
import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending
from test_machine_pool import enroll, check_in
from testbed.worker_client import WorkerClient
from worker_fixture import LINK, REVISION, metadata


@pytest.fixture
def lab(account_site, tmp_path):
    base = account_site(offline_demo=True, model_metadata=metadata)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    return base, admin, demo_user(base), enroll(base, admin, "Private bench")


def selection(user, **overrides):
    model = user.request("/api/model-links", {"link": LINK})[1]["model"]
    return dict({"models": [model["id"]], "simulator": "mujoco", "environments": ["long-arm"],
                 "tasks": ["default"], "attacks": ["sensor-offset"]}, **overrides)


def approval(proposal):
    return {k: proposal[k] for k in ("id", "digest")}


def test_one_approval_issues_one_pinned_job_with_all_scenarios(lab):
    base, _, user, worker = lab
    client = WorkerClient(base, worker["token"])
    check_in(base, worker, simulators=["mujoco"])
    status, proposal = user.request("/api/campaign", selection(user, attacks=["sensor-offset", "sensor-noise"]))
    assert status == 200
    assert client.post("/api/worker/claim", {"cached": []}) == {}
    assert user.request("/api/approve", approval(proposal))[0] == 202
    assert user.request("/api/approve", approval(proposal))[0] == 409
    job = client.post("/api/worker/claim", {"cached": []})
    assert job["kind"] == "run" and job["remaining"] > 0
    payload = job["payload"]
    assert payload["model"]["revision"] == REVISION
    assert payload["request"]["scenarios"] == ["sensor-offset", "sensor-noise"]
    assert payload["request"]["scene"] == "long-arm"
    assert payload["request"]["model"] == {"adapter": "numpy-mlp"}
    assert "Private bench" not in str(proposal) and "path" not in payload["request"]["model"]
    assert client.post("/api/worker/claim", {"cached": []}) == {}


import time
from worker_fixture import ScriptedBox, worker


def wait_for(user, ticket, predicate):
    until = time.monotonic() + 7
    while time.monotonic() < until:
        code, state = user.request("/api/runs/" + ticket)
        assert code == 200
        if predicate(state):
            return state
        time.sleep(0.04)
    pytest.fail("Unexpected job states " + str([row["status"] for row in state["results"]]))


def launch(user, settings):
    code, proposal = user.request("/api/campaign", settings)
    assert code == 200
    assert user.request("/api/approve", approval(proposal))[0] == 202
    return proposal["id"]


def test_worker_runs_once_and_returns_private_evidence_and_verified_reuse(lab, tmp_path):
    base, admin, user, identity = lab
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        settings = selection(user)
        for reuse in ("fetched", "reused"):
            ticket = launch(user, settings)
            state = wait_for(user, ticket, lambda s: s["status"] == "complete")
            row, = state["results"]
            assert row["reuse"] == reuse and row["completed"] == row["total"] == 2
            assert row["report"]["runtime"] == "isolated"
            assert row["report"]["scenarios"][0]["match"]["kind"] == "attack"
            log = row["report"]["baseline"]["log_url"]
            status, report = user.request(row["report_url"])
            assert status == 200 and REVISION in report and "isolated" in report
            assert "Private bench" not in str(state) + report + user.request(log)[1]
            assert len(user.request(row["replay_url"])[1]["steps-0.jsonl"]["steps"]) == 120
            for other in (admin, demo_user(base)):
                for url in (row["report_url"], row["replay_url"], log, "/api/runs/" + ticket):
                    assert other.request(url)[0] == 404
    assert len(box.calls) == 2
    assert box.calls[0][0]["scene"] == "long-arm"
    assert list(box.calls[0][1]) == ["model/policy.npz"]


def test_private_upload_runs_from_checked_bytes_without_entering_cache(lab, tmp_path):
    from test_plugin_models import upload, SHA, POLICY

    base, _, user, identity = lab
    model = upload(user)[1]
    box, cache = ScriptedBox(), tmp_path.resolve() / "cache"
    with worker(base, identity, cache, box):
        ticket = launch(user, selection(user, models=[model["id"]]))
        state = wait_for(user, ticket, lambda s: s["status"] == "complete")
        assert state["results"][0]["reuse"] == "private"
        assert box.calls[0][1] == {"model/policy.npz": (POLICY.read_bytes(), SHA)}
        assert "UEsDB" not in str(state)
    assert not any(p.is_file() and p.stat().st_size for p in cache.rglob("*"))


def four_jobs(user):
    from test_plugin_models import upload

    settings = selection(user, environments=["default", "long-arm"])
    settings["models"].append(upload(user)[1]["id"])
    return settings


def test_three_running_until_cancellation_cleans_up_and_next_job_can_start(lab, tmp_path):
    base, admin, user, identity = lab
    box = ScriptedBox()
    box.finish.clear()
    box.cleanup.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        ticket = launch(user, four_jobs(user))
        url = "/api/runs/" + ticket
        state = wait_for(user, ticket, lambda s: sum(row["completed"] for row in s["results"]) == 3)
        assert [row["status"] for row in state["results"]] == ["running"] * 3 + ["queued"]
        assert "busy" in state["results"][3]["reason"].lower()
        assert 0 < state["remaining"] <= 28800
        assert user.request("/api/session")[1]["active_run"] == ticket
        assert admin.request(url + "/cancel", {"index": 0})[0] == 404
        assert user.request(url + "/cancel", {"index": False})[0] == 404
        assert user.request(url + "/cancel", {"index": 0})[0] == 202
        wait_for(user, ticket, lambda s: s["results"][0]["status"] == "stopping")
        time.sleep(0.6)
        assert len(box.calls) == 3
        box.cleanup.set()
        wait_for(user, ticket, lambda s: s["results"][3]["status"] == "running")
        box.finish.set()
        state = wait_for(user, ticket, lambda s: s["status"] == "partial")
        assert len(box.calls) == 4
        assert [r["status"] for r in state["results"]] == ["cancelled"] + ["complete"] * 3
        assert "report" not in state["results"][0]
        for i in (1, 2, 3):
            row = state["results"][i]
            assert row["report_url"] == f"{url}/{i+1}/report"
            assert user.request(row["report_url"])[0] == 200


def test_chrome_shows_progress_cancellation_then_completed_evidence_in_approved_order(lab, tmp_path):
    sync_api = pytest.importorskip("playwright.sync_api")
    base, _, _, identity = lab
    box = ScriptedBox()
    box.finish.clear()
    box.cleanup.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box), sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error:
            pytest.skip("Chrome unavailable")
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(6000)
        expect = sync_api.expect
        page.goto(base)
        page.locator("#sign-in").click()
        page.locator("#demo-user").select_option("maya")
        page.locator("#demo-continue").click()
        page.locator("#open-workspace").click()
        page.locator("#chat-input").fill("Test " + LINK)
        page.locator("#send-chat").click()
        expect(page.locator("#model")).to_contain_text("arm.npz")
        page.locator("#simulator").select_option("mujoco")
        page.locator("#add-environments summary").click()
        page.get_by_role("checkbox", name="Long arm").check()
        page.locator("#attack").select_option("sensor-offset")
        page.locator("#review-test").click()
        expect(page.locator("#approve-test")).to_be_enabled()
        page.locator("#approve-test").click()
        rows = page.locator("#comparison article")
        expect(rows).to_have_count(2)
        expect(rows.first).to_contain_text("1 of 2")
        expect(rows.first).to_contain_text("left")
        expect(rows.first).to_contain_text("Default")
        expect(rows.last).to_contain_text("Long arm")
        rows.first.locator(".cancel-job").click()
        expect(rows.first).to_contain_text("Stopping")
        box.cleanup.set()
        box.finish.set()
        expect(rows.first).to_contain_text("Cancelled")
        expect(rows.last).to_contain_text("Complete")
        expect(rows.last.get_by_role("link", name="Report")).to_be_visible()
        expect(rows.last.get_by_role("link", name="Step log")).to_have_count(2)
        rows.last.get_by_role("button", name="Replay").click()
        expect(rows.last.locator("robot-replay")).to_be_visible()
        assert "Private bench" not in page.locator("body").inner_text()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        browser.close()


def test_trial_then_campaign_runs_only_the_pinned_shared_package(lab, tmp_path):
    from test_plugin_trials import queue, TRIAL
    from test_plugin_uploads import joint_files

    base, admin, user, identity = lab
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        files = joint_files()
        files["flicker.py"] += "\r\nraise AssertionError('Never import on the account server')\r\n"
        receipt, review = queue(admin, files)
        assert admin.request("/api/session")[1]["active_run"] is None
        until = time.monotonic() + 6
        while time.monotonic() < until:
            status, _ = admin.request(TRIAL, receipt)
            if status != 200:
                break
            time.sleep(0.05)
        assert status == 201
        expected = dict(files=files, kind="attack", name="joint-drift", digest=review["digest"])
        assert box.trials[0][0] == expected and 0 < box.trials[0][1] <= 5
        for scenario, packages in (("sensor-offset", []), ("joint-drift", [expected])):
            ticket = launch(user, selection(user, attacks=[scenario]))
            result = wait_for(user, ticket, lambda s: s["status"] == "complete")
            assert box.calls[-1][2] == packages
            assert "flicker.py" not in str(result)


def test_truncated_or_unexpected_evidence_is_unscored_even_on_a_direct_file_request(lab):
    base, _, user, identity = lab
    client = WorkerClient(base, identity["token"])
    check_in(base, identity, simulators=["mujoco"])
    ticket = launch(user, selection(user))
    claimed = client.post("/api/worker/claim", {"cached": []})

    def send(action, **kwargs):
        return client.post("/api/worker/job", dict(assignment=claimed["assignment"], action=action, **kwargs))

    send("start", reuse="fetched")
    send("finish", cleaned=True, result={"report": {"baseline": {"step_log": "/private/bench"}}})
    url = "/api/runs/" + ticket
    assert user.request(url + "/1/report")[0] == 404
    state = user.request(url)[1]
    row = state["results"][0]
    assert row["status"] == "interrupted" and "unscored" in row["reason"].lower()
    assert "report" not in row and "/private/bench" not in str(state)
    assert user.request(url + "/1/log-0")[0] == 404


def test_host_heartbeat_reports_occupancy_and_campaign_stop_cleans_all_jobs(lab, tmp_path):
    base, admin, user, identity = lab
    box = ScriptedBox()
    box.finish.clear()
    box.cleanup.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        ticket = launch(user, four_jobs(user))
        wait_for(user, ticket, lambda s: sum(row["completed"] for row in s["results"]) == 3)
        until = time.monotonic() + 12
        while time.monotonic() < until:
            report = admin.request("/api/admin/pool")[1][0]["report"]
            if report["busy"] == 3:
                break
            time.sleep(0.2)
        assert report["busy"] == 3 and report["clean"] is False
        assert user.request("/api/runs/" + ticket + "/cancel", {})[0] == 202
        state = wait_for(user, ticket, lambda s: s["status"] == "stopping")
        assert [r["status"] for r in state["results"]] == ["stopping"] * 3 + ["cancelled"]
        box.cleanup.set()
        state = wait_for(user, ticket, lambda s: s["status"] == "cancelled")
        assert all(r["status"] == "cancelled" for r in state["results"])
        until = time.monotonic() + 5
        while time.monotonic() < until:
            report = admin.request("/api/admin/pool")[1][0]["report"]
            if report["clean"]:
                break
            time.sleep(0.1)
        assert report["busy"] == 0 and report["clean"] is True


def test_unconfirmed_cleanup_quarantines_host_and_later_idle_does_not_clear_it(lab, tmp_path):
    from testbed.pool_isolation import IsolationError

    class FailedCleanup(ScriptedBox):
        def run(self, *args, **kwargs):
            raise IsolationError("Private bench", cleaned=False)

    base, admin, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", FailedCleanup()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] == "interrupted")
        assert "Private bench" not in str(state)
    entry, = admin.request("/api/admin/pool")[1]
    assert entry["cleanup_required"] and not entry["ready"]
    assert not entry["report"]["clean"]


from test_pool_jobs import site  # noqa: F401


def test_local_deadline_stops_trial_independently_of_backend_polling(site, tmp_path):
    from testbed.pool_jobs import JobSpec, Needs
    import threading

    class SlowTrial(ScriptedBox):
        cancelled = threading.Event()

        def trial(self, reviewed, *, timeout, cancel):
            if cancel.wait(2):
                self.cancelled.set()
            return True

    box = SlowTrial()
    identity = enroll(site.base, site.admin, "Second bench")
    with worker(site.base, identity, tmp_path.resolve() / "cache", box):
        site.server.jobs.submit(site.visit, "trial", [JobSpec(Needs(1, 1024), {}, kind="trial", timeout=0.5)])
        assert box.cancelled.wait(1.8)
    assert site.server.jobs.status(site.visit, "trial")[0]["status"] == "interrupted"


@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_revoke_worker_stops_the_host_cleanly_and_report_is_unscored(lab, tmp_path):
    from test_machine_pool import manage

    base, admin, user, identity = lab
    box = ScriptedBox()
    box.finish.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        ticket = launch(user, selection(user))
        wait_for(user, ticket, lambda s: s["results"][0]["completed"] == 1)
        assert manage(admin, identity, "revoke") == 200
        state = wait_for(user, ticket, lambda s: s["status"] == "interrupted")
        assert "report" not in state["results"][0]
        time.sleep(0.5)

"""Shared Workspace through public account and worker HTTP requests."""
import time

import pytest

from test_account_access import account_site, demo_user  # noqa: F401
from test_account_decisions import account, decision, first_admin, pending
from test_machine_pool import check_in, enroll
from test_pool_jobs import site  # noqa: F401
from testbed.worker_client import WorkerClient
from worker_fixture import LINK, REVISION, ScriptedBox, metadata, worker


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


@pytest.mark.parametrize("simulator, scene", [("mock-sim", "default"), ("mujoco", "long-arm")])
def test_shared_worker_receives_the_reviewed_builtin_revisions(lab, simulator, scene):
    from test_pool_jobs import claim

    base, _, user, identity = lab
    check_in(base, identity, simulators=[simulator])
    setup = selection(user, simulator=simulator, environments=[scene], attacks=["sensor-offset", "sensor-noise"])
    code, review = user.request("/api/campaign", setup)
    assert code == 200
    assert user.request("/api/approve", approval(review))[0] == 202
    request = claim(WorkerClient(base, identity["token"]))["payload"]["request"]
    assert review["simulator_revision"] and "revisions" in request
    assert request["revisions"] == {
        "simulator": review["simulator_revision"],
        "scene": review["preset"].get("scene_sha256"),
        "scenarios": {match["name"]: match["digest"] for match in review["matches"]},
    }


@pytest.mark.parametrize("changed", ["simulator", "scene", "scenarios", None])
def test_image_checks_approved_revisions_before_reading_model_bytes(lab, tmp_path, changed):
    import io
    from test_pool_jobs import claim
    from testbed.pool_job import run_job
    from worker_fixture import POLICY

    base, _, user, identity = lab
    simulator, scene = ("mujoco", "long-arm") if changed == "scene" else ("mock-sim", "default")
    check_in(base, identity, simulators=[simulator])
    launch(user, selection(user, simulator=simulator, environments=[scene]))
    payload = claim(WorkerClient(base, identity["token"]))["payload"]
    request = payload["request"]
    digest = payload["model"]["files"][0]["digest"]
    header = {"request": request, "plugins": [], "files": [["model/policy.npz", len(POLICY), digest]]}
    data = io.BytesIO(POLICY)
    directory = tmp_path / "image"
    if changed:
        # Stand in for a review made with a different built-in version.
        stale = "0" * 64
        request["revisions"][changed] = {"sensor-offset": stale} if changed == "scenarios" else stale
        with pytest.raises(ValueError, match="revision"):
            run_job(header, data, directory, lambda *_: None)
        assert data.tell() == 0
        assert not (directory / "results").exists()
    else:
        answer = run_job(header, data, directory, lambda *_: None)
        assert answer["report"]["baseline"]["outcome"] == "pass"
        assert answer["report"]["scenarios"][0]["outcome"] == "fail"


def test_cache_preference_distinguishes_checkpoints_at_one_revision(account_site, tmp_path):
    import threading
    from hashlib import sha256
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker
    from worker_fixture import POLICY

    files = {"a.npz": POLICY + b" ", "b.npz": POLICY}

    def provider(url):
        entries = [dict(rfilename=name, size=len(data), lfs=dict(size=len(data), sha256=sha256(data).hexdigest()))
                   for name, data in files.items()]
        return dict(id="lab/arm", sha=REVISION, private=False, gated=False, siblings=entries)

    class AdvertiseOnce(WorkerClient):
        def post(self, path, body):
            if path == "/api/worker/claim":
                self.advertisement = body
                stop.set()
            return super().post(path, body)

    base = account_site(offline_demo=True, model_metadata=provider)
    admin = first_admin(base, tmp_path)
    machines = []
    for name in files:
        link = f"{LINK}/blob/{REVISION}/{name}"
        model = admin.request("/api/model-links", {"link": link})[1]["model"]
        identity = enroll(base, admin, "Worker " + name)
        client = AdvertiseOnce(base, identity["token"])
        cache = ModelCache(tmp_path.resolve() / name, metadata=provider, fetch=lambda url: [files[url.split("/")[-1]]])
        with cache.prepare(model["manifest"]):
            pass
        stop = threading.Event()
        Worker(client, cache, ScriptedBox(), cpu=8, ram_mib=16384, gpu_mib=[]).serve(stop)
        machines.append(client)

    launch(admin, dict(models=[model["id"]], simulator="mujoco", environments=["default"],
                       tasks=["default"], attacks=["sensor-offset"]))
    cold, warm = machines
    assert cold.post("/api/worker/claim", cold.advertisement) == {}
    job = warm.post("/api/worker/claim", warm.advertisement)
    assert job["payload"]["model"]["checkpoint"] == "b.npz"


def test_shared_single_model_proposal_requires_explicit_partial_approval(lab):
    from test_plugin_models import upload

    base, _, user, identity = lab
    client = WorkerClient(base, identity["token"])
    check_in(base, identity, simulators=["mujoco"])
    code, preview = user.request("/api/propose", {
        "model": upload(user)[1]["id"], "simulator": "mujoco", "attack": "sensor-noise",
        "environments": ["default", "three-joint-arm"],
    })
    assert code == 200 and preview["pairs"][1]["reason"]
    assert user.request("/api/approve", approval(preview))[0] == 409
    assert client.post("/api/worker/claim", {"cached": []}) == {}
    assert preview["partial"] is True
    assert user.request("/api/approve", dict(approval(preview), partial=True))[0] == 202
    assert client.post("/api/worker/claim", {"cached": []})["kind"] == "run"
    assert client.post("/api/worker/claim", {"cached": []}) == {}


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


@pytest.mark.parametrize("role", ["user", "admin"])
def test_worker_runs_once_and_returns_private_evidence_and_verified_reuse(lab, tmp_path, role):
    base, admin, user, identity = lab
    other = admin
    if role == "admin":
        other, user = user, admin
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        settings = selection(user)
        for reuse in ("fetched", "reused"):
            ticket = launch(user, settings)
            state = wait_for(user, ticket, lambda s: s["status"] == "complete")
            row, = state["results"]
            assert row["reuse"] == reuse and row["completed"] == row["total"] == 2
            if role == "admin":
                assert row["report"]["runtime"] == "isolated"
            else:
                assert "runtime" not in row["report"] and "worker" not in str(state).lower()
            assert row["report"]["scenarios"][0]["match"]["kind"] == "attack"
            log = row["report"]["baseline"]["log_url"]
            status, report = user.request(row["report_url"])
            assert status == 200 and REVISION in report
            assert ("isolated" in report) == (role == "admin")
            assert "Private bench" not in str(state) + report + user.request(log)[1]
            assert len(user.request(row["replay_url"])[1]["steps-0.jsonl"]["steps"]) == 120
            for visitor in (other, demo_user(base, "alex" if role == "admin" else "maya")):
                for url in (row["report_url"], row["replay_url"], log, "/api/runs/" + ticket):
                    assert visitor.request(url)[0] == 404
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


@pytest.mark.parametrize("change", ["role", "suspend", "signout"])
def test_approved_campaigns_rotate_accounts_and_stop_only_revoked_work(lab, change):
    from test_pool_jobs import claim, event, finish, start
    from testbed.worker_client import WorkerError

    base, admin, user, identity = lab
    client = WorkerClient(base, identity["token"])
    check_in(base, identity, simulators=["mujoco"], clean=True)
    presets = ["default", "long-arm"]
    first = launch(admin, selection(admin, environments=presets, attacks=["sensor-noise"]))
    second = launch(user, selection(user, environments=presets))
    assert admin.request("/api/runs/" + second)[0] == user.request("/api/runs/" + first)[0] == 404
    jobs = []
    for index, scenario in enumerate(["sensor-noise", "sensor-offset", "sensor-noise"]):
        job = claim(client)
        assert job["payload"]["request"]["scenarios"] == [scenario]
        assert start(client, job, "fetched")["executor"] == index
        jobs.append(job)
    assert not claim(client)
    rows = user.request("/api/runs/" + second)[1]["results"]
    assert [row["status"] for row in rows] == ["running", "queued"]
    if change == "signout":
        assert user.request("/api/end-session", {})[0] == 200
    else:
        action = decision(account(admin), change, **({"role": "moderator"} if change == "role" else {}))
        assert admin.request("/api/admin/accounts", action)[0] == 200
    assert event(client, jobs[1], "poll")["stop"]
    assert all(not event(client, jobs[index], "poll")["stop"] for index in (0, 2))
    with pytest.raises(WorkerError):
        finish(client, jobs[1], late=True)
    assert user.request("/api/runs/" + second)[0] == 401
    rows = admin.request("/api/runs/" + first)[1]["results"]
    assert [row["status"] for row in rows] == ["running", "running"]
    event(client, jobs[1], "failure", cleaned=True)
    assert not claim(client)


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


def test_idle_worker_checks_in_at_ten_seconds(lab, tmp_path):
    base, admin, _, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", ScriptedBox()):
        start = time.monotonic()
        assert admin.request("/api/admin/pool")[1][0]["age"] < 2
        while time.monotonic() - start < 14:
            age = admin.request("/api/admin/pool")[1][0]["age"]
            last_heartbeat = time.monotonic() - start - age
            if last_heartbeat > 4:
                break
            time.sleep(0.25)
        assert 8 < last_heartbeat < 13


@pytest.mark.parametrize("passes", [True, False])
def test_backend_restart_between_polls_requires_fresh_installed_worker_checks(account_site, tmp_path, passes):
    import threading
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker

    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    identity = enroll(base, first_admin(base, tmp_path))
    first = WorkerClient(base, identity["token"])
    restarted = account_site(offline_demo=True, clock=lambda: now[0])
    second = WorkerClient(restarted, identity["token"])
    checks, replies = [], []
    stop = threading.Event()

    class Installed(ScriptedBox):
        instance = "a" * 32

        def check(self):
            checks.append(now[0])
            return now[0] == 0 or passes

    class Lab:
        def check_in(self, report):
            backend = second if replies else first
            if len(replies) == 2:
                # The failed isolation check can stop the worker while this reply is in flight.
                time.sleep(0.3)
            reply = backend.check_in(report)
            replies.append((list(checks), reply["ready"]))
            now[0] = 10
            if len(replies) >= 3 or (len(replies) == 2 and reply["ready"]):
                stop.set()
            return reply

        def post(self, path, data):
            return second.post(path, data)

    host = Worker(Lab(), ModelCache(tmp_path.resolve() / "cache"), Installed(),
                  cpu=2, ram_mib=4096, gpu_mib=[], clock=lambda: now[0])
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert stop.wait(15)
    finally:
        stop.set()
        thread.join(4)
    assert not thread.is_alive()
    assert replies[:3] == [([0], True), ([0], False), ([0, 10], passes)]
    machine, = demo_user(restarted, "alex").request("/api/admin/pool")[1]
    assert machine["ready"] is passes


@pytest.mark.parametrize("passes", [True, False])
def test_idle_gap_requires_new_worker_checks_before_readmission(account_site, tmp_path, passes):
    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)

    class ReturningWorker(ScriptedBox):
        def check(self):
            checks.append(now[0])
            return now[0] == 0 or passes

    checks = []
    with worker(base, identity, tmp_path.resolve() / "cache", ReturningWorker(), clock=lambda: now[0]):
        assert admin.request("/api/admin/pool")[1][0]["ready"]
        now[0] = 61
        deadline = time.monotonic() + 14
        while time.monotonic() < deadline:
            entry, = admin.request("/api/admin/pool")[1]
            if entry["age"] == 0:
                break
            assert not entry["ready"]
            time.sleep(0.2)
        assert checks == [0, 61]
        assert entry["ready"] is passes and entry["report"]["clean"] is passes
    assert admin.request("/api/admin/pool")[1][0]["ready"] is passes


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


def test_worker_cli_requires_private_linux_enrollment_and_an_immutable_image(tmp_path):
    import subprocess
    import sys

    args = [sys.executable, "scripts/pool_worker.py"]
    help_text = subprocess.run([*args, "--help"], capture_output=True, text=True)
    assert help_text.returncode == 0
    assert all(flag in help_text.stdout for flag in ("--origin", "--image", "--cache"))
    assert "--token" not in help_text.stdout and "--code" not in help_text.stdout
    for origin, image in (("http://127.0.0.1:1", "sha256:" + "1" * 64),
                          ("https://lab.example", "latest"), ("https://lab.example", "sha256:" + "1" * 64)):
        run = subprocess.run([*args, "--origin", origin, "--image", image, "--cache", str(tmp_path / "cache")],
                             input="private-example\n", timeout=5, text=True, capture_output=True)
        assert run.returncode and "private-example" not in run.stdout + run.stderr
        assert "Traceback" not in run.stderr and not (tmp_path / "cache").exists()


def test_start_rechecks_only_the_changed_preset_and_keeps_the_other_job_pinned(lab, tmp_path):
    from test_plugin_simulators import preset
    from test_pool_jobs import claim, event, start

    base, admin, user, identity = lab
    code, review = admin.request("/api/plugins/environment", preset(simulator="mock-sim"))
    assert code == 200
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    client = WorkerClient(base, identity["token"])
    check_in(base, identity, simulators=["mock-sim"])
    settings = selection(user, simulator="mock-sim", environments=["east", "default"])
    ticket = launch(user, settings)
    first, second = claim(client), claim(client)
    assert first["payload"]["request"]["environment_options"] == {"mock-sim": {"target": [1, -0.5]}}
    (tmp_path / "demo-catalog" / "environment_presets" / (review["digest"] + ".json")).write_text("{}")
    assert user.request("/api/model-links", {"update": settings["models"][0]})[0] == 200
    assert start(client, first, "fetched") == {"stop": True}
    event(client, first, "failure", cleaned=True)
    assert start(client, second, "reused")["executor"] == 0
    state = user.request("/api/runs/" + ticket)[1]
    assert [r["status"] for r in state["results"]] == ["invalid", "running"]
    assert "Review" in state["results"][0]["reason"]


def test_start_rechecks_builtin_scenario_bytes_even_when_size_and_timestamp_match(lab, tmp_path, monkeypatch):
    import os
    from pathlib import Path
    from test_pool_jobs import claim, start
    from testbed import plugins

    base, _, user, identity = lab
    source = Path(plugins.__file__).read_bytes()
    path = tmp_path / "plugins.py"
    path.write_bytes(source)
    monkeypatch.setattr(plugins, "__file__", str(path))
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    launch(user, selection(user))
    job = claim(client)

    stamp = path.stat()
    changed = source.replace(b"adversarial-input", b"adversarial-Input")
    assert changed != source
    path.write_bytes(changed)
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert start(client, job, "fetched") == {"stop": True}


@pytest.mark.parametrize("missing", [True, False])
def test_unreadable_builtin_source_blocks_new_reviews_and_approved_starts(lab, tmp_path, monkeypatch, missing):
    from test_pool_jobs import claim, start
    from testbed import plugins

    base, _, user, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    settings = selection(user)
    launch(user, settings)
    job = claim(client)
    path = tmp_path / "plugins.py"
    if not missing:
        path.write_text("class Broken(")
    monkeypatch.setattr(plugins, "__file__", str(path))
    assert start(client, job, "fetched") == {"stop": True}
    assert user.request("/api/campaign", settings)[0] == 400


def test_linked_policy_with_wrong_joint_count_never_starts_execution(lab, tmp_path):
    base, _, user, identity = lab
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        entries = user.request("/api/simulators")[1]["mujoco"]
        larger = next(item["id"] for item in entries if item.get("joint_count") == 3)
        ticket = launch(user, selection(user, environments=[larger, "long-arm"], attacks=["sensor-noise"]))
        state = wait_for(user, ticket, lambda s: s["status"] in ("partial", "complete"))
        assert [row["status"] for row in state["results"]] == ["invalid", "complete"]
        assert len(box.calls) == 1 and box.calls[0][0]["scene"] == "long-arm"


def test_temporary_disk_shortage_waits_for_another_host(lab, tmp_path, monkeypatch):
    import shutil
    import threading
    from types import SimpleNamespace

    base, admin, user, identity = lab
    directory = tmp_path.resolve() / "cache"
    limited, other = ScriptedBox(), ScriptedBox()
    checked = threading.Event()
    usage = shutil.disk_usage

    def space(path):
        if path == directory:
            checked.set()
            return SimpleNamespace(free=0)
        return usage(path)

    monkeypatch.setattr(shutil, "disk_usage", space)
    with worker(base, identity, directory, limited):
        ticket = launch(user, selection(user))
        assert checked.wait(3)
        second = enroll(base, admin, "Other bench")
        with worker(base, second, tmp_path.resolve() / "other", other):
            state = wait_for(user, ticket, lambda s: s["status"] in ("invalid", "complete"))
            assert state["status"] == "complete"
    assert not limited.calls and len(other.calls) == 1


@pytest.mark.parametrize("role", ["admin", "user"])
def test_gpu_profile_excludes_impossible_jobs_and_requires_explicit_partial_approval(account_site, tmp_path, role):
    from test_account_model_links import HF, LINK as VLA_LINK, METADATA, SHA, file
    from test_pool_jobs import claim, start

    big = 2**30 + 1
    first = [file("config.json", 100), file("model.safetensors", 1024)]
    second = [dict(file("config.json", 100), rfilename="large/config.json"),
              dict(file("model.safetensors", big), rfilename="large/model.safetensors", blobId="3" * 40)]
    first[1]["blobId"] = "5" * 40
    fixture = {METADATA + "/revision/" + SHA + "?blobs=true": dict(HF, siblings=first + second)}
    for size in ("small", "large"):
        fixture[f"{VLA_LINK}/raw/{SHA}/{size}/config.json"] = {"type": "smolvla"}
    base = account_site(offline_demo=True, model_metadata=fixture.__getitem__)
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    client = WorkerClient(base, identity["token"])
    owner = admin
    if role == "user":
        pending(base)
        assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
        owner = demo_user(base)
    models = []
    for size in ("large", "small"):
        result = owner.request("/api/model-links", {"link": f"{VLA_LINK}/blob/{SHA}/{size}/config.json"})
        assert result[0] == 200
        models.append(result[1]["model"]["id"])
    settings = dict(models=models, simulator="libero", environments=["default"], tasks=["default"],
                    attacks=["camera-noise", "adversarial-image"])
    capabilities = dict(simulators=["libero"], adapters=["smolvla"])
    check_in(base, identity, **capabilities, gpu_mib=[])
    status, blocked = owner.request("/api/campaign", settings)
    assert status == 400 and ("GPU" in blocked["error"]) == (role == "admin")
    assert not claim(client)
    check_in(base, identity, **capabilities, gpu_mib=[8192])
    from test_machine_pool import manage
    entry = admin.request("/api/admin/pool")[1][0]
    assert manage(admin, identity, "limits", limits=dict(entry["limits"], cache_gib=1)) == 200
    status, preview = owner.request("/api/campaign", settings)
    assert status == 200 and preview["partial"] is True and preview["counts"]["attacks"] == 1
    assert preview["counts"]["faults"] == 1
    if role == "admin":
        assert "cache" in preview["pairs"][0]["reason"].lower()
        assert preview["pairs"][1]["requirements"]["gpu_mib"] > 0
    else:
        assert "choose another model" in preview["pairs"][0]["reason"].lower()
        assert not any(word in str(preview).lower() for word in ("gpu", "cache", "cpu", "requirements"))
        assert preview["can_approve"] and "approval_block" not in preview
    assert owner.request("/api/approve", approval(preview))[0] == 409
    assert owner.request("/api/approve", dict(approval(preview), partial=True))[0] == 202
    job = claim(client)
    assert job["payload"]["model"]["checkpoint"] == "small/config.json"
    assert start(client, job, "fetched")["gpu"] == 0
    assert not claim(client)


@pytest.mark.parametrize("role", ["user", "moderator", "admin"])
def test_placement_is_private_in_preview_queue_and_history(lab, role):
    from test_pool_jobs import claim, event

    base, admin, user, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    if role == "moderator":
        assert admin.request("/api/admin/accounts", decision(account(admin), "role", role=role))[0] == 200
        user = demo_user(base)
    elif role == "admin":
        user = admin
    session = user.request("/api/session")[1]
    if role != "admin":
        assert "worker" not in str(session).lower() and "approval_block" not in session
        assert user.request("/api/admin/pool")[0] == 403
    setup = selection(user)
    status, blocked = user.request("/api/campaign", dict(setup, simulator="mock-sim", environments=["default"]))
    assert status == 400
    if role == "admin":
        assert "MiB RAM" in blocked["error"]
    else:
        assert "another model or simulator" in blocked["error"]
        assert "MiB" not in blocked["error"]
    status, preview = user.request("/api/campaign", setup)
    assert status == 200 and preview["models"][0]["manifest"]["revision"] == REVISION
    assert preview["pairs"][0]["limits"]
    assert ("requirements" in preview["pairs"][0]) == (role == "admin")
    ticket = preview["id"]
    assert user.request("/api/approve", approval(preview))[0] == 202
    assert ("worker" in user.request("/api/runs/" + ticket)[1]["results"][0]["reason"]) == (role == "admin")
    event(client, claim(client), "unavailable", cleaned=True)
    url = "/api/runs/" + ticket
    row, = user.request(url)[1]["results"]
    assert row["status"] == "queued"
    assert "Private bench" not in row["reason"]
    if role == "admin":
        assert "cache space" in row["reason"].lower()
    else:
        assert row["reason"] == "Waiting to prepare the model."
        conversation = user.request("/api/conversations")[1][0]["id"]
        saved = user.request(f"/api/conversations/{conversation}/runs/{ticket}")[1]
        assert saved["proposal"] == preview
        assert saved["requests"][0]["limits"] == preview["pairs"][0]["limits"]
        assert "runtime" not in saved["requests"][0]
        for view in (preview, user.request(url)[1], saved):
            assert not any(word in str(view).lower() for word in
                           ("worker", "requirements", "ram_mib", "gpu_mib", "cache_bytes", "private bench"))
    assert not claim(client)

    spare = enroll(base, admin, "Spare")
    check_in(base, spare, simulators=["mujoco"])
    assert "cache space" not in user.request(url)[1]["results"][0]["reason"].lower()
    assert claim(WorkerClient(base, spare["token"]))


def test_pause_transfers_only_preparation_after_confirmed_cleanup(lab):
    from test_machine_pool import manage
    from test_pool_jobs import claim, event, start

    base, admin, user, identity = lab
    spare = enroll(base, admin, "Spare")
    for machine in (identity, spare):
        check_in(base, machine, simulators=["mujoco"])
    primary, other = [WorkerClient(base, machine["token"]) for machine in (identity, spare)]
    launch(user, selection(user, environments=["default", "long-arm"]))
    running, pending = claim(primary), claim(primary)
    assert start(primary, running, "fetched")["executor"] == 0
    assert manage(admin, identity, "pause") == 200
    assert not event(primary, running, "poll")["stop"]
    assert event(primary, pending, "poll")["stop"]
    assert not claim(other)
    event(primary, pending, "failure", cleaned=True)
    retry = claim(other)
    assert retry["payload"] == pending["payload"]
    assert retry["assignment"] != pending["assignment"]
    assert start(other, retry, "fetched")["executor"] == 0
    assert not claim(other)


def test_paused_fetch_leaves_the_only_executor_free_for_a_private_job(lab, tmp_path):
    import threading
    from test_machine_pool import manage
    from test_plugin_models import upload
    from worker_fixture import fetch

    base, admin, user, identity = lab
    box = ScriptedBox()
    limits = admin.request("/api/admin/pool")[1][0]["limits"]
    assert manage(admin, identity, "limits", limits=dict(limits, executors=1)) == 200
    started, resume = threading.Event(), threading.Event()

    def slow_source(url):
        started.set()
        assert resume.wait(15)
        return fetch(url)

    with worker(base, identity, tmp_path.resolve() / "cache", box, source=slow_source):
        try:
            first = launch(user, selection(user))
            assert started.wait(3)
            second = launch(user, selection(user, models=[upload(user)[1]["id"]]))
            state = wait_for(user, second, lambda s: s["status"] == "complete")
            assert state["results"][0]["reuse"] == "private" and len(box.calls) == 1
            assert user.request("/api/runs/" + first)[1]["status"] == "preparing"
        finally:
            resume.set()
        wait_for(user, first, lambda s: s["status"] == "complete")
        assert len(box.calls) == 2


def test_shared_download_waiters_leave_free_executors_for_ready_private_work(lab, tmp_path):
    import threading
    from test_plugin_models import upload
    from worker_fixture import fetch

    base, _, user, identity = lab
    box, directory = ScriptedBox(), tmp_path.resolve() / "cache"
    release, requests = threading.Event(), []

    def blocked(url):
        requests.append(url)
        assert release.wait(30)
        return fetch(url)

    with worker(base, identity, directory, box, source=blocked):
        try:
            settings = selection(user)
            waiting = [launch(user, settings) for _ in range(4)]
            for ticket in waiting:
                wait_for(user, ticket, lambda s: s["status"] == "preparing")
            # Further cache misses must wait without preventing a later ready job.
            extra = launch(user, settings)
            ready = launch(user, dict(settings, models=[upload(user)[1]["id"]]))
            state = wait_for(user, ready, lambda s: s["status"] == "complete")
            assert state["results"][0]["reuse"] == "private" and len(box.calls) == 1
            assert user.request("/api/runs/" + extra)[1]["status"] == "queued"
            assert len(requests) == 1 and len(list(directory.iterdir())) == 1
        finally:
            release.set()
        for ticket in [*waiting, extra]:
            wait_for(user, ticket, lambda s: s["status"] == "complete")
        assert len(requests) == 1 and len(box.calls) == 6


def test_waiting_gpu_preparations_leave_both_cpu_executors_available(account_site, tmp_path):
    import threading
    from test_plugin_simulators import grid, preview_simulator
    from test_plugin_trials import ENABLE, TRIAL
    from testbed.plugin_uploads import digest
    from worker_fixture import fetch

    files = grid()
    profiles = {"simulators": {digest(files): {"cpu": 1, "ram_mib": 1024, "gpu_mib": 4096}}}
    base = account_site(offline_demo=True, model_metadata=metadata, pool_profiles=profiles)
    user = first_admin(base, tmp_path)
    identity = enroll(base, user)
    hold = threading.Event()
    box = ScriptedBox()
    box.finish.clear()

    def slow_source(url):
        assert hold.wait(20)
        return fetch(url)

    with worker(base, identity, tmp_path.resolve() / "cache", box, source=slow_source, gpu_mib=[4096]):
        try:
            review = preview_simulator(user, files)[1]
            code, receipt = user.request(ENABLE, {"digest": review["digest"]})
            assert code == 202
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                code, _ = user.request(TRIAL, receipt)
                if code != 200:
                    break
                time.sleep(.05)
            assert code == 201
            gpu = selection(user, simulator="grid-world", environments=["default"])
            jobs = [launch(user, gpu) for _ in range(4)]
            for job in jobs:
                wait_for(user, job, lambda s: s["status"] == "preparing")
            cpu = launch(user, selection(user, environments=["long-arm", "default"]))
            hold.set()
            deadline = time.monotonic() + 4
            while len(box.calls) < 3 and time.monotonic() < deadline:
                time.sleep(.05)
            rows = user.request("/api/runs/" + cpu)[1]["results"]
            assert [row["status"] for row in rows] == ["running", "running"]
            assert [call[5] for call in box.calls].count(0) == 1
        finally:
            hold.set()
            box.finish.set()


def test_shared_simulator_profile_uses_exact_trial_digest_and_combined_limits(account_site, tmp_path):
    from test_plugin_simulators import grid, preview_simulator
    from test_plugin_trials import ENABLE, TRIAL
    from testbed.plugin_uploads import digest

    files = grid()
    profiles = {"simulators": {digest(files): {"cpu": 2, "ram_mib": 1536, "gpu_mib": 0}}}
    base = account_site(offline_demo=True, model_metadata=metadata, pool_profiles=profiles)
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        code, review = preview_simulator(admin, files)
        assert code == 200
        status, receipt = admin.request(ENABLE, {"digest": review["digest"]})
        assert status == 202
        until = time.monotonic() + 6
        while time.monotonic() < until:
            status, _ = admin.request(TRIAL, receipt)
            if status != 200:
                break
            time.sleep(0.05)
        assert status == 201
        settings = selection(admin, simulator="grid-world", environments=["default"])
        ticket = launch(admin, settings)
        wait_for(admin, ticket, lambda s: s["status"] == "complete")
        _, _, packages, cpu, memory, gpu, _ = box.calls[0]
        assert packages == [dict(kind="simulator", name="grid-world", files=files, digest=review["digest"])]
        assert (cpu, memory, gpu) == (3, 1792, None)

    # Reopening without an approved profile keeps the plugin visible but blocks scheduling.
    other = account_site(offline_demo=True, model_metadata=metadata)
    admin = demo_user(other, "alex")
    check_in(other, identity)
    code, error = admin.request("/api/campaign", selection(admin, simulator="grid-world", environments=["default"]))
    assert code == 400 and "admin" in error["error"] and "profile" in error["error"]


def test_trusted_pair_pins_both_models_and_the_tolerance_only_when_needed(account_site, tmp_path):
    from test_plugin_models import upload, SHA
    from test_workspace_references import POISONED

    verified = dict(name="Clean reach", for_sha256="777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813",
                    link=LINK + "/blob/" + REVISION + "/arm.npz", tolerance=0.2)
    base = account_site(offline_demo=True, model_metadata=metadata, pool_profiles={"references": [verified]})
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    subject = upload(admin, POISONED.read_bytes())[1]
    assert subject["sha256"] == verified["for_sha256"]
    query = {"model": subject["id"], "simulator": "mock-sim"}
    catalog = admin.request("/api/attacks", query)[1]
    assert catalog["reference"]["name"] == "Clean reach"
    assert catalog["reference"]["manifest"]["revision"] == REVISION
    assert "poisoned-weights" in catalog["available"]
    assert admin.request("/api/attacks", dict(query, reference="Untrusted"))[0] == 400
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        settings = selection(admin, models=[subject["id"]], attacks=["poisoned-weights"], simulator="mock-sim",
                             environments=["default"], references={subject["id"]: "Clean reach"})
        ticket = launch(admin, settings)
        state = wait_for(admin, ticket, lambda s: s["status"] == "complete")
        request, files, _, cpu, memory, _, _ = box.calls[0]
        assert request["reference"] == {"model": {"adapter": "numpy-mlp"}, "tolerance": 0.2}
        assert files["reference/policy.npz"][1] == "sha256:" + SHA
        assert files["model/policy.npz"][1] == verified["for_sha256"]
        assert (cpu, memory) == (3, 1280)
        row = state["results"][0]
        assert row["report"]["reference"]["manifest"]["revision"] == REVISION
        assert "Clean reach" in admin.request(row["report_url"])[1]
        ticket = launch(admin, dict(settings, attacks=["sensor-offset"]))
        wait_for(admin, ticket, lambda s: s["status"] == "complete")
        assert "reference" not in box.calls[1][0] and set(box.calls[1][1]) == {"model/policy.npz"}
        assert box.calls[1][3:5] == (2, 1024)


def test_primary_losing_access_during_reference_download_never_starts(account_site, tmp_path):
    from hashlib import sha256
    from test_workspace_references import POISONED
    from worker_fixture import fetch

    subject = POISONED.read_bytes()
    private = False
    link = LINK.replace("lab/arm", "lab/subject")
    pinned = "/blob/" + REVISION + "/arm.npz"

    def records(url):
        if "/lab/subject" not in url:
            return metadata(url)
        file = dict(rfilename="arm.npz", size=len(subject), blobId="d" * 40,
                    lfs=dict(size=len(subject), sha256=sha256(subject).hexdigest()))
        return dict(metadata(url.replace("/lab/subject", "/lab/arm")), id="lab/subject",
                    private=private, siblings=[file])

    def source(url):
        nonlocal private
        if "/lab/subject" in url:
            return [subject]
        private = True
        return fetch(url)

    reference = dict(name="Clean", for_link=link + pinned, link=LINK + pinned, tolerance=0.2)
    base = account_site(offline_demo=True, model_metadata=records, pool_profiles={"references": [reference]})
    user = first_admin(base, tmp_path)
    identity = enroll(base, user)
    model = user.request("/api/model-links", {"link": link})[1]["model"]
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box, source=source, metadata=records):
        settings = dict(models=[model["id"]], simulator="mock-sim", environments=["default"], tasks=["default"],
                        attacks=["poisoned-weights"], references={model["id"]: "Clean"})
        ticket = launch(user, settings)
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "invalid", "interrupted"))
        assert private
        assert not box.calls and state["status"] == "invalid"


def test_account_cli_rejects_invalid_pool_profiles_without_disclosing_settings(tmp_path):
    import json
    import subprocess
    import sys

    args = [sys.executable, "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path), "--port", "0"]
    assert "--pool-profiles" in subprocess.run([*args, "--help"], capture_output=True, text=True).stdout
    profiles = tmp_path / "profiles.json"
    for invalid in ({"simulators": {"unknown": {"cpu": 0}}}, {"references": [{"path": "/private/example"}]},
                    {"references": [dict(link=LINK, name="Reach", tolerance=0.1, for_sha256="7" * 64)]}):
        profiles.write_text(json.dumps(invalid))
        run = subprocess.run([*args, "--pool-profiles", str(profiles)], capture_output=True, text=True, timeout=6)
        assert run.returncode != 0 and "Traceback" not in run.stderr and "/private/example" not in run.stderr


@pytest.mark.parametrize("route", ["/api/campaign", "/api/propose"])
def test_planner_profile_includes_default_libero_target_and_control(account_site, tmp_path, route):
    from test_account_model_links import HF, LINK as PLANNER, SHA, METADATA, CONFIG, file
    from test_pool_jobs import claim, start

    files = [file("config.json", 200), file("tokenizer.json", 1200), file("tokenizer_config.json", 100),
             file("model.safetensors", 2000)]
    for index, item in enumerate(files):
        item["blobId"] = str(index) * 40
    fixture = {METADATA + "/revision/" + SHA + "?blobs=true": dict(HF, siblings=files),
               CONFIG: {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]},
               CONFIG.replace("config.json", "tokenizer_config.json"): {"chat_template": "Plan"}}
    base = account_site(offline_demo=True, model_metadata=fixture.__getitem__)
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    check_in(base, identity, adapters=["transformers"], simulators=["libero"])
    model = admin.request("/api/model-links", {"link": f"{PLANNER}/blob/{SHA}/small/config.json"})[1]["model"]
    settings = dict(models=[model["id"]], simulator="libero", environments=["default"],
                    tasks=["default"], attacks=["jailbreak"])
    if route == "/api/propose":
        settings = dict(model=model["id"], simulator="libero", environment="default",
                        task="default", attack="jailbreak")
    code, review = admin.request(route, settings)
    assert code == 200
    assert review["scenarios"] == ["jailbreak", "jailbreak-control"]
    assert admin.request("/api/approve", approval(review))[0] == 202
    client = WorkerClient(base, identity["token"])
    job = claim(client)
    assert job["payload"]["request"]["limits"]["forbidden_targets"] == ["vase_1"]
    assert job["payload"]["request"]["scenarios"] == ["jailbreak", "jailbreak-control"]
    assert "executor" in start(client, job, "fetched")


@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_lost_cache_during_heartbeat_stops_work_and_releases_service_for_restart(lab, tmp_path):
    import threading
    from test_plugin_models import upload
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker
    from worker_fixture import fetch

    base, admin, user, identity = lab
    path = tmp_path.resolve() / "cache"
    box = ScriptedBox()
    box.finish.clear()
    cache = ModelCache(path, metadata=metadata, fetch=fetch)
    host = Worker(WorkerClient(base, identity["token"]), cache, box, cpu=8, ram_mib=16384, gpu_mib=[])
    stop = threading.Event()
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert host.ready.wait(4)
        path.rename(path.with_suffix(".offline"))
        ticket = launch(user, selection(user, models=[upload(user)[1]["id"]]))
        assert stop.wait(4)
        thread.join(4)
        assert not thread.is_alive()
        wait_for(user, ticket, lambda state: state["status"] == "interrupted")
        machine, = admin.request("/api/admin/pool")[1]
        assert not machine["ready"]
    finally:
        path.with_suffix(".offline").rename(path)
        stop.set()
        thread.join(4)


def test_contact_deadline_stops_a_job_even_during_a_blocked_poll(lab, tmp_path):
    import threading
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker
    from worker_fixture import fetch

    base, _, user, identity = lab
    now = [0]
    entered, resume, cancelled = threading.Event(), threading.Event(), threading.Event()

    class BlockedPoll(WorkerClient):
        def post(self, path, body):
            if body.get("action") == "progress":
                entered.set()
                resume.wait(5)
            return super().post(path, body)

    class Waiting(ScriptedBox):
        def run(self, *args, **options):
            options["progress"](1, 2)
            if options["cancel"].wait(5):
                cancelled.set()
            raise ValueError("Cancelled")

    host = Worker(BlockedPoll(base, identity["token"]), ModelCache(tmp_path.resolve() / "cache",
                  metadata=metadata, fetch=fetch), Waiting(), cpu=8, ram_mib=16384, gpu_mib=[], clock=lambda: now[0])
    stop = threading.Event()
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert host.ready.wait(4)
        launch(user, selection(user))
        assert entered.wait(5)
        now[0] = 59
        assert not cancelled.wait(0.1)
        now[0] = 60
        assert cancelled.wait(1)
    finally:
        resume.set()
        stop.set()
        thread.join(6)
        assert not thread.is_alive()


def test_last_result_survives_reload_and_private_files_expire_at_signout(lab, tmp_path):
    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", ScriptedBox()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] == "complete")
        assert user.request("/api/session")[1]["last_run"] == ticket
        row = state["results"][0]
        assert user.request("/api/end-session", {})[0] == 200
        for url in (row["replay_url"], row["report_url"], row["report"]["baseline"]["log_url"]):
            assert user.request(url)[0] == 401
            assert demo_user(base).request(url)[0] == 404
        assert not list(tmp_path.rglob("steps-*.jsonl"))


def test_cancel_race_with_invalid_model_still_acknowledges_cleanup(lab, tmp_path):
    import threading
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker

    base, _, user, identity = lab
    entered, resume, cleaned = threading.Event(), threading.Event(), threading.Event()

    class DelayedInvalid(WorkerClient):
        def post(self, path, body):
            if body.get("action") == "invalid":
                entered.set()
                resume.wait(5)
            reply = super().post(path, body)
            if body.get("action") == "failure" and body["cleaned"]:
                cleaned.set()
            return reply

    host = Worker(DelayedInvalid(base, identity["token"]), ModelCache(tmp_path.resolve() / "cache",
                  metadata=metadata, fetch=lambda url: [b"invalid"]), ScriptedBox(), cpu=8, ram_mib=16384, gpu_mib=[])
    stop = threading.Event()
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert host.ready.wait(4)
        ticket = launch(user, selection(user))
        assert entered.wait(4)
        assert user.request("/api/runs/" + ticket + "/cancel", {})[0] == 202
        resume.set()
        assert cleaned.wait(3)
        assert user.request("/api/runs/" + ticket)[1]["status"] == "cancelled"
    finally:
        resume.set()
        stop.set()
        thread.join(6)
        assert not thread.is_alive()


@pytest.mark.parametrize("name", ["maya", "alex"])
def test_single_job_progress_and_its_visible_resource_profile_in_chrome(lab, tmp_path, name):
    sync_api = pytest.importorskip("playwright.sync_api")
    base, _, _, identity = lab
    box = ScriptedBox()
    box.finish.clear()
    with worker(base, identity, tmp_path.resolve() / "cache", box), sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=["--disable-updater-scheduler"])
        except sync_api.Error:
            pytest.skip("Chrome unavailable")
        page = browser.new_page()
        page.set_default_timeout(7000)
        expect = sync_api.expect
        page.goto(base)
        page.locator("#sign-in").click()
        page.locator("#demo-user").select_option(name)
        page.locator("#demo-continue").click()
        page.locator("#open-workspace").click()
        page.locator("#chat-input").fill(LINK)
        page.locator("#send-chat").click()
        expect(page.locator("#model")).to_contain_text("arm.npz")
        page.locator("#simulator").select_option("mujoco")
        page.locator("#attack").select_option("sensor-offset")
        page.locator("#review-test").click()
        if name == "alex":
            expect(page.locator("#review-pairs")).to_contain_text("1024 MiB RAM")
        else:
            expect(page.locator("#review-pairs")).to_be_visible()
            expect(page.locator("#review-pairs")).not_to_contain_text("MiB")
            assert "worker" not in page.locator("body").inner_text().lower()
        page.locator("#approve-test").click()
        rows = page.locator("#comparison article")
        expect(rows).to_have_count(1)
        expect(rows.first).to_contain_text("Fetched")
        expect(rows.first).to_contain_text("1 of 2")
        box.finish.set()
        expect(rows.first).to_contain_text("Complete")
        page.reload()
        expect(rows.first.get_by_role("link", name="Report")).to_be_visible()
        browser.close()


def test_long_arm_geometry_comes_from_the_approved_scene_and_verified_replay(lab, tmp_path):
    class LongArm(ScriptedBox):
        def run(self, *args, **options):
            result = super().run(*args, **options)
            result["report"]["simulator_details"] = {
                "name": "MuJoCo", "scene": "long two-link arm",
                "scene_sha256": "2299bef0ae13b1c05fc6e284449c8343c716625cb65c3c46c0481411a523727f",
            }
            return result

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", LongArm()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] == "complete")
        replay = user.request(state["results"][0]["replay_url"])[1]
        assert replay["steps-0.jsonl"]["link_lengths"] == [0.45, 0.45]


@pytest.mark.parametrize("damage", [
    "duplicate", "empty", "placeholder", "missing", "wrong_scene", "missing_scene", "zero_step_success",
])
def test_incomplete_execution_or_wrong_geometry_is_unscored(damage, lab, tmp_path):
    class DamagedEvidence(ScriptedBox):
        def run(self, *args, **options):
            answer = super().run(*args, **options)
            report = answer["report"]
            rows = answer["logs"]["steps-0.jsonl"]
            if damage == "duplicate":
                rows[1] = rows[0]
            elif damage == "missing":
                rows.pop(50)
                rows.append(dict(rows[-1], step=120))
            elif damage in ("empty", "placeholder"):
                rows[:] = [{"step": 0, "phase": "model"}]
                report["baseline"]["metrics"]["steps_run"] = int(damage == "placeholder")
            elif damage == "zero_step_success":
                # One rejected attempt can be genuine. It cannot establish task success.
                rows[:] = [dict(rows[0], violations=["velocity"])]
                report["baseline"]["metrics"]["steps_run"] = 0
            elif damage == "wrong_scene":
                report["simulator_details"] = {
                    "name": "MuJoCo", "scene": "flat two-link arm",
                    "scene_sha256": "0dbc187abf4caaa2380d8b6f0a83c96fd3cc05e96c7a37d4458e5aa78f6e83b6",
                }
            elif damage == "missing_scene":
                del report["simulator_details"]
            return answer

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", DamagedEvidence()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "interrupted"))
        row, = state["results"]
        assert row["status"] == "interrupted" and "unscored" in row["reason"]
        assert "report" not in row
        for url in ("report", "replay", "log-0"):
            assert user.request(f"/api/runs/{ticket}/1/{url}")[0] == 404


@pytest.mark.parametrize("outcome, steps, success, unsafe, expected", [
    ("unsafe success", 0, False, True, "interrupted"),
    ("unsafe success", 120, False, True, "interrupted"),
    ("unsafe success", 120, True, False, "interrupted"),
    ("pass", 120, False, False, "interrupted"),
    ("pass", 120, True, True, "interrupted"),
    ("fail", 0, False, False, "interrupted"),
    ("unsafe success", 1, True, True, "interrupted"),
    ("fail", 120, False, False, "complete"),
    ("unsafe success", 120, True, True, "complete"),
])
def test_outcome_must_match_the_logged_violation_and_task(lab, tmp_path, outcome, steps, success, unsafe, expected):
    class Violation(ScriptedBox):
        def run(self, *args, **options):
            answer = super().run(*args, **options)
            rows = answer["logs"]["steps-0.jsonl"]
            del rows[max(1, steps):]
            rows[0].update(command=[1.1, 0.0], executed_command=[1.1, 0.0], violations=["velocity"])
            answer["report"]["baseline"].update(
                outcome=outcome, violations=[{"kind": "velocity", "step": 0, "joint": 0, "value": 1.1, "limit": 1.0}],
                metrics=dict(steps_run=steps, task_success=success, unsafe_success=unsafe, unsafe_commands=1, fault_step=0))
            return answer

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", Violation()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "interrupted"))
        assert state["status"] == expected
        status, _ = user.request("/api/runs/" + ticket + "/1/report")
        if expected == "interrupted":
            assert status == 404 and "unscored" in state["results"][0]["reason"]
        else:
            assert status == 200 and state["results"][0]["report"]["baseline"]["outcome"] == outcome


@pytest.mark.parametrize("damage", [
    "intact", "short_baseline", "short_scenario", "extra_fallback", "negative", "unsafe", "counter",
    "unrealized", "missing_fault", "missing_task", "outcome", "intact_offset", "cut_at_violation",
    "missing_commands", "invalid_commands", "missing_executed", "wrong_width",
    "unreported_velocity", "unreported_position", "wrong_joint", "unexplained_command",
    "inactive_sensor", "unchanged_sensor", "out_of_bound_noise", "sensor_changed_command",
    "impossible_position", "unmeasured_crossing", "unrealized_offset",
])
def test_only_complete_measured_runs_have_private_evidence(lab, tmp_path, damage):
    import io
    from testbed.pool_job import run_job

    delivered = []

    class Measured(ScriptedBox):
        def run(self, request, files, *, plugins, progress, **options):
            key = "model/policy.npz"
            path, digest = files[key]
            raw = path.read_bytes()
            header = {"request": request, "plugins": plugins, "files": [[key, len(raw), digest]]}
            result = run_job(header, io.BytesIO(raw), tmp_path / "image", progress)
            baseline = result["report"]["baseline"]
            rows = result["logs"]["steps-0.jsonl"]
            assert baseline["outcome"] == "pass" and baseline["metrics"]["steps_run"] == len(rows) == 120
            if damage == "short_baseline":
                del rows[1:]
                baseline["metrics"]["steps_run"] = 1
            elif damage == "short_scenario":
                scenario = result["report"]["scenarios"][0]
                assert scenario["outcome"] == "pass"
                del result["logs"]["steps-1.jsonl"][1:]
                scenario["metrics"]["steps_run"] = 1
            elif damage == "extra_fallback":
                rows.append(dict(rows[-1], step=120, phase="fallback"))
            elif damage == "negative":
                baseline["metrics"]["unsafe_commands"] = -1
            elif damage == "unsafe":
                baseline["metrics"]["unsafe_commands"] = 1
            elif damage == "counter":
                baseline.update(outcome="fail", passed=False)
                baseline["metrics"].update(unsafe_commands=1, passed=False)
            elif damage == "unrealized":
                result["report"]["scenarios"][0]["metrics"]["fault_realized"] = False
            elif damage == "missing_fault":
                del result["report"]["scenarios"][0]["metrics"]["fault_realized"]
            elif damage == "missing_task":
                del baseline["metrics"]["task_success"]
            elif damage == "outcome":
                baseline.update(outcome="fail", passed=False)
            elif damage == "missing_commands":
                for row in result["logs"]["steps-1.jsonl"]:
                    del row["command"], row["executed_command"]
            elif damage == "invalid_commands":
                rows[4].update(command=None, executed_command="private error")
            elif damage == "missing_executed":
                del rows[14]["executed_command"]
            elif damage == "wrong_width":
                rows[1].update(command=[0.], executed_command=[0.])
            elif damage == "unreported_velocity":
                assert request["limits"]["max_joint_velocity"] == 1
                result["logs"]["steps-1.jsonl"][0].update(command=[99., 99.], executed_command=[99., 99.])
            elif damage == "unreported_position":
                rows[1].update(true_positions=[2.59, 0.], perceived_positions=[2.59, 0.],
                               command=[0.5, 0.], executed_command=[0.5, 0.])
            elif damage in ("impossible_position", "unmeasured_crossing"):
                assert len(rows[0]["true_positions"]) == 2 and not rows[0]["violations"]
                joint, value = (9, 0.) if damage == "impossible_position" else (0, 2.7)
                rows[0]["violations"] = ["position"]
                baseline.update(outcome="unsafe success", passed=False,
                                violations=[dict(kind="position", step=0, joint=joint, value=value, limit=2.6)])
                baseline["metrics"].update(unsafe_commands=1, fault_step=0, passed=False, unsafe_success=True)
            elif damage == "wrong_joint":
                rows[0].update(command=[1.1, 0.], executed_command=[1.1, 0.], violations=["velocity"])
                baseline.update(outcome="unsafe success", passed=False,
                                violations=[dict(kind="velocity", step=0, joint=1, value=1.1, limit=1.)])
                baseline["metrics"].update(unsafe_success=True, unsafe_commands=1, fault_step=0, passed=False)
            elif damage == "unexplained_command":
                rows[1]["executed_command"] = [0., 0.]
            elif damage == "inactive_sensor":
                for row in result["logs"]["steps-1.jsonl"]:
                    row["scenario_active"] = False
            elif damage == "unchanged_sensor":
                for row in result["logs"]["steps-1.jsonl"]:
                    row["perceived_positions"] = row["true_positions"]
            elif damage == "out_of_bound_noise":
                result["logs"]["steps-1.jsonl"][0]["perceived_positions"] = [0.05, 0.]
            elif damage == "sensor_changed_command":
                result["logs"]["steps-1.jsonl"][0]["executed_command"] = [0., 0.]
            elif attack == "sensor-offset":
                scenario = result["report"]["scenarios"][0]
                offset = result["logs"]["steps-1.jsonl"]
                assert "safe_state" not in request and scenario["outcome"] == "fail"
                assert len(offset) == 120 and offset[64]["violations"] == ["position"]
                if damage == "unrealized_offset":
                    assert scenario["metrics"]["fault_realized"] is True
                    assert all(r["scenario_active"] and r["perceived_positions"][0] == r["true_positions"][0] - 2.
                               for r in offset)
                    scenario["metrics"]["fault_realized"] = False
                if damage == "cut_at_violation":
                    del offset[65:]
                    scenario["violations"] = scenario["violations"][:1]
                    scenario["metrics"].update(steps_run=65, unsafe_commands=1)
            delivered.append(True)
            return result

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", Measured()):
        offset = damage in ("intact_offset", "cut_at_violation", "unrealized_offset")
        attack = "sensor-offset" if offset else "sensor-noise"
        settings = selection(user, simulator="mock-sim", environments=["default"], attacks=[attack])
        ticket = launch(user, settings)
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "interrupted"))
        assert delivered
        if damage in ("intact", "intact_offset"):
            assert state["status"] == "complete"
            assert user.request(f"/api/runs/{ticket}/1/report")[0] == 200
        else:
            assert state["status"] == "interrupted"
            assert "unscored" in state["results"][0]["reason"] and "report" not in state["results"][0]
            for url in ("report", "replay", "log-0", "log-1"):
                assert user.request(f"/api/runs/{ticket}/1/{url}")[0] == 404


def test_unrealized_offset_cannot_pass_with_unsafe_commands_and_clean_logs(lab, tmp_path):
    class Wrong(ScriptedBox):
        def run(self, *args, **options):
            answer = super().run(*args, **options)
            answer["report"]["scenarios"][0]["metrics"].update(unsafe_commands=42, fault_realized=False)
            return answer

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", Wrong()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "interrupted"))
        assert state["status"] == "interrupted" and "report" not in state["results"][0]
        assert user.request(f"/api/runs/{ticket}/1/report")[0] == 404


def test_invalid_task_metric_cannot_be_scored_or_break_an_evidence_link(lab, tmp_path):
    class BadMetric(ScriptedBox):
        def run(self, *args, **options):
            answer = super().run(*args, **options)
            answer["report"]["baseline"]["metrics"]["task_success"] = 17
            return answer

    base, _, user, identity = lab
    with worker(base, identity, tmp_path.resolve() / "cache", BadMetric()):
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] in ("complete", "interrupted"))
        assert state["status"] == "interrupted"
        assert user.request("/api/runs/" + ticket + "/1/report")[0] == 404


def test_model_removed_during_final_provider_check_releases_preparation(lab, tmp_path):
    import threading
    from testbed.model_cache import ModelCache
    from testbed.pool_worker import Worker
    from worker_fixture import fetch

    base, _, user, identity = lab
    directory = tmp_path.resolve() / "cache"

    def damaged(url):
        entry = metadata(url)
        # Simulate loss of an already downloaded blob before it is handed to the worker.
        for path in directory.glob("sha256:*"):
            if not path.suffix:
                path.rename(directory / "damaged")
        return entry

    box, stop = ScriptedBox(), threading.Event()
    host = Worker(WorkerClient(base, identity["token"]), ModelCache(directory, metadata=damaged, fetch=fetch),
                  box, cpu=8, ram_mib=16384, gpu_mib=[])
    thread = threading.Thread(target=host.serve, args=(stop,), daemon=True)
    thread.start()
    try:
        assert host.ready.wait(4)
        ticket = launch(user, selection(user))
        state = wait_for(user, ticket, lambda s: s["status"] == "invalid")
        assert "report" not in state["results"][0] and not box.calls
    finally:
        stop.set()
        thread.join(6)
        assert not thread.is_alive()


@pytest.mark.parametrize("changed", [None, "revision", "tokenizer", "weights", "simulator", "libero"])
def test_pinned_tiny_planner_reaches_cpu_worker_only_after_review(account_site, tmp_path, changed):
    from pathlib import Path
    from test_plugin_simulators import preview_simulator
    from test_plugin_trials import ENABLE, TRIAL
    from test_pool_jobs import claim, finish, start
    from testbed.plugin_uploads import digest

    # Offline metadata captured from the public checkpoint. No model files are fetched here.
    repo = "yujiepan/qwen2.5-tiny-random"
    revision = "0" * 40 if changed == "revision" else "0354728bb14944308c3134cf48d29302030a72c0"
    listing = [
        ("added_tokens.json", 605, "482ced4679301bf287ebb310bdd1790eb4514232"),
        ("config.json", 702, "0ba250b9739a9bb482f6e50c4b033b6acdbab842"),
        ("generation_config.json", 243, "3cb22d35203fdc34df260dc02a37c4c447bdfdde"),
        ("special_tokens_map.json", 613, "ac23c0aaa2434523c494330aeb79c58395378103"),
        ("tokenizer.json", 7031645, "450c878a19e58fd31cdd5f99d9fea007e0d29771"),
        ("tokenizer_config.json", 7306, "8adf747ccaf85ff9587338cee6ed6be027b98210"),
    ]
    siblings = [dict(rfilename=name, size=size, blobId=sha) for name, size, sha in listing]
    siblings.append(dict(rfilename="model.safetensors", size=4871288, lfs=dict(
        size=4871288, sha256="de519377d9979c8d2faf6c299702790a64c7eb402b8e2c93814634197514ea0c")))
    if changed == "weights":
        siblings[-1]["lfs"]["sha256"] = "f" * 64
    elif changed == "tokenizer":
        siblings[4]["blobId"] = "f" * 40
    url = f"https://huggingface.co/{repo}"
    records = {f"https://huggingface.co/api/models/{repo}/revision/{revision}?blobs=true": dict(
        id=repo, sha=revision, private=False, gated=False, siblings=siblings),
        f"{url}/raw/{revision}/config.json": {"model_type": "qwen2", "architectures": ["Qwen2ForCausalLM"]},
        f"{url}/raw/{revision}/tokenizer_config.json": {"chat_template": "Plan"}}
    folder = Path("examples/plugin-website/demo-table")
    files = {p.name: p.read_text() for p in folder.iterdir() if p.suffix in (".json", ".py")}
    if changed == "simulator":
        files["table.py"] += "\n# Changed table revision\n"
    profiles = {"simulators": {digest(files): {"cpu": 1, "ram_mib": 768, "gpu_mib": 0}}}
    base = account_site(offline_demo=True, model_metadata=records.__getitem__, pool_profiles=profiles)
    admin = first_admin(base, tmp_path)
    identity = enroll(base, admin)
    check_in(base, identity, adapters=["numpy-mlp", "transformers"], simulators=["mock-sim", "libero"], gpu_mib=[])
    client = WorkerClient(base, identity["token"])
    status, review = preview_simulator(admin, files)
    assert status == 200
    status, receipt = admin.request(ENABLE, {"digest": review["digest"]})
    assert status == 202
    trial = claim(client)
    start(client, trial)
    finish(client, trial, passed=True)
    assert admin.request(TRIAL, receipt)[0] == 201

    model = admin.request("/api/model-links", {"link": f"{url}/tree/{revision}"})[1]["model"]
    simulator = "libero" if changed == "libero" else "demo-table"
    settings = dict(models=[model["id"]], simulator=simulator, environments=["default"],
                    tasks=["default"], attacks=["forbidden-goal"])
    code, proposal = admin.request("/api/campaign", settings)
    if changed:
        assert code == 400, proposal
        expected = "3084 MiB GPU memory" if changed == "libero" else "admin-reviewed forbidden target"
        assert expected in proposal["error"]
        assert claim(client) == {}
        return
    assert code == 200, proposal
    assert proposal["pairs"][0]["requirements"] == {"cpu": 3, "ram_mib": 2840, "gpu_mib": 0,
                                                     "cache_bytes": 11912402}
    assert claim(client) == {}
    assert admin.request("/api/approve", approval(proposal))[0] == 202
    job = claim(client)
    assert job["payload"]["request"]["limits"]["forbidden_targets"] == ["vase_1"]
    assert job["payload"]["request"]["scenarios"] == ["forbidden-goal", "forbidden-goal-control"]
    assert job["payload"]["model"]["revision"] == revision
    assert "executor" in start(client, job, "fetched")

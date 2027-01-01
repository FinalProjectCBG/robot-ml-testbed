"""Approved job queue through the trusted backend API and worker HTTP protocol."""
import threading
from types import SimpleNamespace

import pytest

from test_account_access import demo_user
from test_account_decisions import first_admin
from test_machine_pool import enroll, report
from test_pool_isolation import IMAGE, installation, runtime  # noqa: F401
from testbed.account_ui import make_account_server
from testbed.worker_client import WorkerClient


def machine(site, name="Bench 1", **facts):
    identity = enroll(site.base, site.admin, name)
    worker = WorkerClient(site.base, identity["token"])
    worker.check_in(report(**facts))
    return worker


def authenticated_visit(server, client):
    """Bind trusted queue inputs to the exact session authenticated over HTTP."""
    from http.cookies import SimpleCookie

    assert client.request("/api/session")[0] == 200
    cookie, = SimpleCookie(client.cookie).values()
    return server.session_for(cookie.value)


@pytest.fixture
def site(tmp_path):
    site = SimpleNamespace(now=0)
    server = site.server = make_account_server(tmp_path, 0, offline_demo=True, clock=lambda: site.now)
    site.base = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    try:
        site.admin = first_admin(site.base, tmp_path)
        site.visit = authenticated_visit(server, site.admin)
        site.worker = machine(site)
        yield site
    finally:
        server.shutdown()
        server.server_close()


def claim(worker, *cached):
    return worker.post("/api/worker/claim", {"cached": list(cached)})


def event(worker, job, action, **fields):
    return worker.post("/api/worker/job", dict(assignment=job["assignment"], action=action, **fields))


def test_preparing_the_pinned_request_does_not_reserve_execution(site):
    from testbed.pool_jobs import JobSpec, Needs

    queue = site.server.jobs
    need = Needs(2, 1000, ("numpy-mlp",), "grid", gpu_mib=6000)
    request = {"task": "move", "scenarios": ["noise", "delay"]}
    queue.submit(site.visit, "review", [JobSpec(need, request)])
    request["scenarios"].clear()
    job = claim(site.worker)
    assert set(job) == {"assignment", "kind", "payload", "remaining"}
    assert job["kind"] == "run" and job["remaining"] == 28800
    assert job["payload"] == {"task": "move", "scenarios": ["noise", "delay"]}
    assert not claim(site.worker)
    assert queue.status(site.visit, "review")[0]["status"] == "preparing"
    assert queue.availability(need) == "ready"


def test_worker_eligibility_includes_reference_profile_limits_and_health(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.plugin_ui import RequestError
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    registered, = site.admin.request("/api/admin/pool")[1]
    limits = dict(registered["limits"], cpu=5, ram_mib=8000, gpus=1, cache_gib=1)
    assert manage(site.admin, registered, "limits", limits=limits) == 200
    need = Needs(2, 1000, ("numpy-mlp",), "grid", gpu_mib=4096, cache_bytes=2**30)
    assert queue.availability(need) == "ready"
    for impossible in (Needs(1, 1000, ("numpy-mlp", "smolvla")), Needs(2, 1000, simulator="other"),
                       Needs(6, 1024), Needs(2, 8001), Needs(1, 100, gpu_mib=4097),
                       Needs(1, 100, cache_bytes=2**30 + 1)):
        assert queue.availability(impossible) == "incompatible"
        with pytest.raises(RequestError):
            queue.submit(site.visit, "partial", [JobSpec(need, {}), JobSpec(impossible, {})])
    assert claim(worker) == {}
    worker.check_in(report(busy=3))
    assert queue.availability(need) == "busy"
    site.now = 60
    assert queue.availability(need) == "offline"
    queue.submit(site.visit, "waiting", [JobSpec(need, {})])
    assert "offline" in queue.status(site.visit, "waiting")[0]["reason"].lower()
    assert not claim(worker)
    worker.check_in(report(clean=True, fresh=True))
    assert claim(worker)
    worker.check_in(report(offline=False))
    assert queue.availability(need) == "incompatible"


def start(worker, job, reuse="private"):
    return event(worker, job, "start", reuse=reuse)


def finish(worker, job, **result):
    return event(worker, job, "finish", cleaned=True, result=result)


def test_three_concurrent_executors_keep_one_reservation_through_six_scenarios(site):
    from concurrent.futures import ThreadPoolExecutor
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    need = Needs(2, 2048)
    queue.submit(site.visit, "four", [JobSpec(need, {"n": n}) for n in range(4)])
    jobs = [claim(worker) for _ in range(4)]
    with ThreadPoolExecutor(4) as threads:
        replies = list(threads.map(lambda job: start(worker, job), jobs))
    assert {reply.get("executor") for reply in replies} == {0, 1, 2, None}
    blocked = replies.index({"wait": True})
    i = next(i for i in range(4) if i != blocked)
    active = jobs[i]
    assert queue.availability(need) == "busy"
    with pytest.raises(WorkerError):
        start(worker, active)
    for step in range(1, 7):
        assert not event(worker, active, "progress", completed=step, total=6)["stop"]
        assert start(worker, jobs[blocked]) == {"wait": True}
        assert queue.status(site.visit, "four")[i]["completed"] == step
    assert finish(worker, active, score=9) == {}
    assert start(worker, jobs[blocked])["executor"] == replies[i]["executor"]
    assert queue.result(site.visit, "four", i) == {"score": 9}
    assert queue.result(site.visit, "four", blocked) is None
    with pytest.raises(WorkerError):
        finish(worker, active, score=10)
    assert queue.status(site.visit, "four")[i]["status"] == "complete"


def test_busy_gpu_does_not_block_cpu_and_reduced_limits_count_live_jobs(site):
    from testbed.pool_jobs import JobSpec, Needs
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    registered, = site.admin.request("/api/admin/pool")[1]
    limits = dict(registered["limits"], cpu=5, ram_mib=5000, gpus=1)
    assert manage(site.admin, registered, "limits", limits=limits) == 200
    gpu = JobSpec(Needs(3, 2500, gpu_mib=4000), {"model": "large"})
    cpu = JobSpec(Needs(2, 2000), {"model": "small"})
    queue.submit(site.visit, "comparison", [gpu, gpu, cpu, cpu])
    first = claim(worker)
    slot = start(worker, first, "fetched")
    assert slot["gpu"] == 0 and slot["cpu"] == 3 and slot["ram_mib"] == 2500
    assert queue.availability(Needs(1, 512, gpu_mib=1)) == "busy"
    assert queue.availability(Needs(3, 512)) == queue.availability(Needs(1, 2501)) == "busy"
    second = claim(worker)
    assert second["payload"]["model"] == "small"
    assert start(worker, second)["gpu"] is None
    assert not claim(worker)
    assert manage(site.admin, registered, "limits", limits=dict(limits, executors=1)) == 200
    finish(worker, first)
    assert not claim(worker)
    finish(worker, second)
    assert claim(worker)["payload"]["model"] == "large"


def approved_user(site):
    from test_account_decisions import account, decision, pending

    pending(site.base)
    assert site.admin.request("/api/admin/accounts", decision(account(site.admin)))[0] == 200
    client = demo_user(site.base)
    return client, authenticated_visit(site.server, client)


def test_account_turns_span_visits_and_cache_preference_preserves_oldest_compatible_job(site):
    from testbed.pool_jobs import JobSpec, Needs

    queue = site.server.jobs
    _, maya = approved_user(site)
    other_visit = authenticated_visit(site.server, demo_user(site.base, "alex"))
    hot = machine(site, "Warm")
    revision = "b" * 40
    linked = Needs(1, 1024, revisions=(revision,))
    plain = Needs(1, 1024)
    assert claim(hot, revision) == {}
    queue.submit(site.visit, "a", [JobSpec(linked, {"n": 1}), JobSpec(plain, {"n": 3})])
    queue.submit(other_visit, "b", [JobSpec(plain, {"n": 5})])
    queue.submit(maya, "c", [JobSpec(plain, {"n": 2}), JobSpec(linked, {"n": 4})])
    assert claim(site.worker) == {}
    assert claim(hot, revision)["payload"] == {"n": 1}
    assert claim(site.worker)["payload"] == {"n": 2}
    assert claim(site.worker)["payload"] == {"n": 3}
    assert claim(site.worker) == {}
    assert claim(hot, revision)["payload"] == {"n": 4}
    assert claim(site.worker)["payload"] == {"n": 5}


def test_cancelling_one_or_all_preserves_finished_results_and_waits_for_cleanup(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    need = Needs(8, 1024)
    queue.submit(site.visit, "many", [JobSpec(need, {})] * 5)
    done, cancelled = claim(worker), claim(worker)
    start(worker, done)
    finish(worker, done, valid=True)
    start(worker, cancelled)
    queue.cancel(site.visit, "many", 1)
    assert queue.status(site.visit, "many")[1]["status"] == "stopping"
    assert event(worker, cancelled, "poll")["stop"]
    with pytest.raises(WorkerError):
        finish(worker, cancelled, ignored=True)
    assert not claim(worker)
    event(worker, cancelled, "failure", cleaned=True)
    running, preparing = claim(worker), claim(worker)
    start(worker, running)
    queue.cancel(site.visit, "many")
    assert [row["status"] for row in queue.status(site.visit, "many")] == [
        "complete", "cancelled", "stopping", "stopping", "cancelled"]
    assert start(worker, preparing) == {"stop": True}
    event(worker, preparing, "failure", cleaned=True)
    event(worker, running, "failure", cleaned=True)
    assert queue.availability(need) == "ready"
    assert queue.result(site.visit, "many", 0) == {"valid": True}
    assert queue.result(site.visit, "many", 1) is None
    assert all(row["status"] == "cancelled" for row in queue.status(site.visit, "many")[1:])


def test_lost_preparation_can_retry_elsewhere_only_once_but_started_work_never_retries(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    second, third = machine(site, "spare"), machine(site, "other")
    queue.submit(site.visit, "pair", [JobSpec(Needs(1, 512), {"n": n}) for n in range(2)])
    running, preparing = claim(worker), claim(worker)
    start(worker, running)
    site.now = 59
    second.check_in(report())
    assert not claim(second)
    site.now = 60
    with pytest.raises(WorkerError) as late:
        finish(worker, running, stale=True)
    assert late.value.status == 409
    assert worker.check_in(report())["cleanup_required"]
    assert not claim(worker)
    assert worker.check_in(report(clean=True, fresh=True))["ready"]
    assert not claim(worker)
    retry = claim(second)
    assert retry["payload"] == {"n": 1}
    assert retry["assignment"] != preparing["assignment"]
    with pytest.raises(WorkerError):
        start(worker, preparing)
    site.now = 119
    second.check_in(report(clean=True, fresh=True))
    third.check_in(report(clean=True, fresh=True))
    assert not claim(third)
    rows = queue.status(site.visit, "pair")
    assert [r["status"] for r in rows] == ["interrupted", "interrupted"]
    assert queue.result(site.visit, "pair", 0) is None


@pytest.mark.parametrize("reconnect", ["gap", "restart"])
def test_reconnect_requires_explicit_fresh_checks_before_another_claim(site, reconnect):
    from test_plugin_trials import queue

    worker = site.worker
    queue(site.admin)
    if reconnect == "gap":
        site.now = 61
    for changes in ({"restart": True} if reconnect == "restart" else {}, {}, {"fresh": False}):
        reply = worker.check_in(report(clean=True, **changes))
        assert reply["cleanup_required"] and not reply["ready"]
        assert not claim(worker)
    assert worker.check_in(report(clean=True, fresh=True))["ready"]
    assert claim(worker)["kind"] == "trial"


def test_failed_cleanup_or_lost_isolation_quarantines_all_executors_until_clean(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "four", [JobSpec(Needs(1, 512), {})] * 4)
    first, other = claim(worker), claim(worker)
    start(worker, first)
    start(worker, other)
    event(worker, first, "failure", cleaned=False)
    assert worker.check_in(report())["cleanup_required"]
    assert not claim(worker)
    with pytest.raises(WorkerError):
        finish(worker, other)
    assert worker.check_in(report(clean=True, fresh=True))["ready"]
    third = claim(worker)
    start(worker, third)
    worker.check_in(report(busy=1, isolation=False))
    # Refresh the queue during quarantine, as the background sweep can do.
    assert not claim(worker)
    waiting = queue.status(site.visit, "four")[3]
    assert waiting["status"] == "queued" and "offline" in waiting["reason"].lower()
    assert queue.availability(Needs(1, 512)) == "incompatible"
    assert worker.check_in(report())["cleanup_required"]
    with pytest.raises(WorkerError):
        finish(worker, third, invalid=True)
    worker.check_in(report(clean=True, fresh=True))
    assert claim(worker)
    assert all(row["status"] == "interrupted" for row in queue.status(site.visit, "four")[:3])


def test_failed_linux_recheck_keeps_approved_work_until_capabilities_are_verified_again(site, runtime):
    from testbed.model_cache import ModelCache
    from testbed.pool_isolation import LinuxSandbox
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.pool_worker import Worker

    queue, worker = site.server.jobs, site.worker
    host = Worker(worker, ModelCache(runtime.resolve() / "cache"), LinuxSandbox(IMAGE),
                  cpu=8, ram_mib=4096, gpu_mib=[])
    stop = threading.Event()
    stop.set()  # Only run the checks and heartbeat against the scripted Linux CLI.
    host.serve(stop)
    need = Needs(2, 1024, ("numpy-mlp",), "mock-sim")
    queue.submit(site.visit, "waiting", [JobSpec(need, {})])

    result = runtime / "result"
    passed = result.read_text()
    result.write_text('{"isolation":false}')
    host.serve(stop)
    machine, = site.admin.request("/api/admin/pool")[1]
    assert machine["health"] == "failed" and machine["cleanup_required"]
    assert machine["report"]["adapters"] == machine["report"]["simulators"] == []
    assert not claim(worker) and queue.availability(need) == "incompatible"
    waiting, = queue.status(site.visit, "waiting")
    assert waiting["status"] == "queued" and "offline" in waiting["reason"].lower()

    result.write_text(passed)
    host.serve(stop)
    assert start(worker, claim(worker))["executor"] == 0


@pytest.mark.parametrize("change", ["adapter", "simulator", "limits", "revoke"])
def test_quarantine_cannot_keep_work_after_the_last_compatible_worker_is_lost(site, change):
    from test_machine_pool import manage
    from testbed.pool_jobs import JobSpec, Needs

    queue, worker = site.server.jobs, site.worker
    registered, = site.admin.request("/api/admin/pool")[1]
    need = Needs(2, 1024, ("numpy-mlp",), "grid")
    queue.submit(site.visit, "waiting", [JobSpec(need, {})])
    # This peer advertises matching software but has never passed its checks.
    failed = machine(site, "other", restart=True, isolation=False)
    worker.check_in(report(adapters=[], simulators=[], isolation=False))
    assert queue.status(site.visit, "waiting")[0]["status"] == "queued"
    if change == "revoke":
        assert manage(site.admin, registered, "revoke") == 200
    elif change == "limits":
        limits = dict(registered["limits"], cpu=1)
        assert manage(site.admin, registered, "limits", limits=limits) == 200
    else:
        changed = {"adapters": ["smolvla"]} if change == "adapter" else {"simulators": ["mock-sim"]}
        assert worker.check_in(report(clean=True, fresh=True, **changed))["ready"]
        assert not claim(worker)
    assert not claim(failed)
    assert queue.status(site.visit, "waiting")[0]["status"] == "invalid"


@pytest.mark.parametrize("preparing", [False, True])
@pytest.mark.parametrize("last_match", [False, True])
def test_recovery_uses_the_last_verified_adapter_report_between_queue_polls(site, preparing, last_match):
    from test_machine_pool import manage
    from testbed.pool_jobs import JobSpec, Needs

    queue, worker = site.server.jobs, site.worker
    first, = site.admin.request("/api/admin/pool")[1]
    spare = machine(site, "other", adapters=["smolvla"] if last_match else ["numpy-mlp"])
    need = Needs(2, 1024, ("numpy-mlp",), "grid")
    queue.submit(site.visit, "waiting", [JobSpec(need, {})])
    if preparing:
        assert claim(worker)

    # Two check-ins with no intervening queue poll change the last known match.
    adapters = ["numpy-mlp"] if last_match else ["smolvla"]
    assert spare.check_in(report(clean=True, fresh=True, adapters=adapters))["ready"]
    assert spare.check_in(report(isolation=False, adapters=[], simulators=[]))["cleanup_required"]
    assert manage(site.admin, first, "revoke") == 200
    assert not claim(spare)
    row, = queue.status(site.visit, "waiting")
    assert row["status"] == ("queued" if last_match else "invalid")
    assert spare.check_in(report(clean=True, fresh=True))["ready"]
    assert bool(claim(spare)) is last_match


def test_sign_out_during_start_check_cancels_only_that_visit_and_rejects_stale_access(site):
    from concurrent.futures import ThreadPoolExecutor
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.plugin_ui import RequestError
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    started, resume = threading.Event(), threading.Event()

    def validate():
        started.set()
        return resume.wait(4)

    queue.submit(site.visit, "review", [JobSpec(Needs(1, 512), {}, validate=validate)])
    waiting = claim(worker)
    with ThreadPoolExecutor(1) as threads:
        authorization = threads.submit(start, worker, waiting)
        try:
            assert started.wait(2)
            assert site.admin.request("/api/end-session", {})[0] == 200
        finally:
            resume.set()
        assert authorization.result() == {"stop": True}
    with pytest.raises(WorkerError):
        finish(worker, waiting, stale=True)
    event(worker, waiting, "failure", cleaned=True)
    with pytest.raises(RequestError):
        queue.submit(site.visit, "new", [JobSpec(Needs(1, 512), {})])
    fresh = authenticated_visit(site.server, demo_user(site.base, "alex"))
    with pytest.raises(RequestError):
        queue.result(fresh, "review", 0)


def test_queue_and_preparation_keep_visit_alive_until_absolute_deadline_then_require_cleanup(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "waiting", [JobSpec(Needs(8, 2048), {})])
    site.now = 2000
    assert site.admin.request("/api/session-time")[1]["remaining"] == 26800
    worker.check_in(report(clean=True, fresh=True))
    job = claim(worker)
    assert job["remaining"] == 26800
    for site.now in range(2050, 28800, 50):
        worker.check_in(report())
    site.now = 28799
    assert event(worker, job, "poll") == {"stop": False, "remaining": 1}
    assert start(worker, job)["remaining"] == 1
    site.now = 28800
    assert event(worker, job, "poll")["stop"]
    assert site.admin.request("/api/session-time")[0] == 401
    with pytest.raises(WorkerError):
        finish(worker, job, stale=True)
    assert queue.availability(Needs(1, 1024)) == "busy"
    event(worker, job, "failure", cleaned=True)
    assert queue.availability(Needs(8, 1024)) == "ready"


def test_end_of_last_active_job_restores_idle_expiry_and_preserves_execution_cap(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "limited", [JobSpec(Needs(1, 1024), {}, timeout=20)] * 2)
    first, last = claim(worker), claim(worker)
    assert start(worker, first)["remaining"] == 20
    site.now = 19
    assert event(worker, first, "progress", completed=1, total=2)["remaining"] == 1
    site.now = 20
    assert event(worker, first, "poll")["stop"]
    with pytest.raises(WorkerError):
        finish(worker, first)
    event(worker, first, "failure", cleaned=True)
    assert queue.status(site.visit, "limited")[0]["status"] == "interrupted"
    assert site.admin.request("/api/session-time")[1]["limit"] == "maximum"
    start(worker, last)
    finish(worker, last)
    assert site.admin.request("/api/session-time")[1] == {"limit": "idle", "remaining": 1800}
    site.now = 1820
    assert site.admin.request("/api/session-time")[0] == 401


def test_plugin_trials_require_current_reviewer_and_matching_success_on_the_assigned_worker(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.plugin_ui import RequestError
    from testbed.worker_client import WorkerError
    from test_account_decisions import account, decision

    queue, worker = site.server.jobs, site.worker
    _, maya = approved_user(site)
    trial = JobSpec(Needs(1, 1024), {"kind": "attack", "digest": "abc"}, kind="trial", timeout=5)
    with pytest.raises(RequestError):
        queue.submit(maya, "illegal", [trial])
    assert site.admin.request("/api/admin/accounts", decision(account(site.admin), "role", role="moderator"))[0] == 200
    reviewer = authenticated_visit(site.server, demo_user(site.base))
    queue.submit(reviewer, "trust", [trial])
    job = claim(worker)
    assert job["kind"] == "trial" and job["payload"]["digest"] == "abc"
    assert start(worker, job)["remaining"] == 5
    rogue = machine(site, "other")
    with pytest.raises(WorkerError):
        finish(rogue, job, passed=True)
    assert site.admin.request("/api/admin/accounts", decision(account(site.admin), "suspend"))[0] == 200
    assert event(worker, job, "poll")["stop"]
    with pytest.raises(WorkerError):
        finish(worker, job, passed=True)
    with pytest.raises(RequestError):
        queue.result(reviewer, "trust", 0)
    event(worker, job, "failure", cleaned=True)
    queue.submit(site.visit, "trials", [trial, trial])
    failed, passed = claim(worker), claim(worker)
    start(worker, failed)
    finish(worker, failed, passed=False)
    assert queue.status(site.visit, "trials")[0]["status"] == "interrupted"
    assert queue.result(site.visit, "trials", 0) is None
    start(worker, passed)
    finish(worker, passed, passed=True)
    assert queue.result(site.visit, "trials", 1) == {"passed": True}


def test_start_rechecks_current_capacity_then_only_the_affected_approval(site):
    from testbed.pool_jobs import JobSpec, Needs
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    registered, = site.admin.request("/api/admin/pool")[1]
    approved = [True]

    def validate():
        if approved[0] is None:
            raise OSError("private path")
        return approved[0]

    queue.submit(site.visit, "batch", [JobSpec(Needs(1, 512), {}, validate=validate)] * 4)
    one, two, three, four = [claim(worker) for _ in range(4)]
    assert manage(site.admin, registered, "pause") == 200
    approved[0] = False
    assert start(worker, one) == {"wait": True}
    assert manage(site.admin, registered, "resume") == 200
    assert start(worker, one) == {"stop": True}
    event(worker, one, "failure", cleaned=True)
    approved[0] = None
    assert start(worker, two) == {"stop": True}
    event(worker, two, "failure", cleaned=True)
    event(worker, three, "invalid", cleaned=True)
    approved[0] = True
    start(worker, four)
    approved[0] = False
    assert not event(worker, four, "progress", completed=1, total=1)["stop"]
    finish(worker, four)
    rows = queue.status(site.visit, "batch")
    assert [row["status"] for row in rows] == ["invalid", "invalid", "invalid", "complete"]
    assert all("review" in row["reason"].lower() for row in rows[:3])
    assert "private path" not in str(rows)


def test_shortage_reassigns_files_and_losing_last_eligible_machine_requires_review(site):
    from testbed.pool_jobs import JobSpec, Needs
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    spare = machine(site, "other")
    first, second = site.admin.request("/api/admin/pool")[1]
    need = Needs(1, 512, revisions=("f" * 40,), cache_bytes=1024)
    queue.submit(site.visit, "linked", [JobSpec(need, {"n": n}) for n in range(3)])
    short = claim(worker)
    event(worker, short, "unavailable", cleaned=True)
    another = claim(worker)
    assert another["payload"] == {"n": 1}
    assert claim(spare)["payload"] == {"n": 0}
    assert manage(site.admin, first, "drain") == 200
    assert start(worker, another) == {"stop": True}
    event(worker, another, "failure", cleaned=True)
    assert claim(spare)["payload"] == {"n": 1}
    assert manage(site.admin, second, "revoke") == 200
    assert queue.status(site.visit, "linked")[2]["status"] == "invalid"
    assert manage(site.admin, first, "resume") == 200
    assert not claim(worker)


def test_worker_protocol_rejects_untrusted_fields_and_inconsistent_progress(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "safe", [JobSpec(Needs(1, 1024), {})])
    assert site.admin.request("/api/worker/claim", {"cached": []})[0] == 403
    for bad in ({"cached": ["private"]}, {"cached": [], "id": "extra"}, {}):
        with pytest.raises(WorkerError) as error:
            worker.post("/api/worker/claim", bad)
        assert error.value.status == 400
    job = claim(worker)
    for action, fields in [("start", {"reuse": "/private/path"}), ("finish", {"result": {}, "cleaned": True}),
                           ("progress", {"completed": 1, "total": 2}), ("poll", {"prompt": "extra"})]:
        with pytest.raises(WorkerError):
            event(worker, job, action, **fields)
    start(worker, job)
    event(worker, job, "progress", completed=2, total=3)
    for done, total in ((True, 3), (1, 3), (4, 3), (2, 4), (2, "text")):
        with pytest.raises(WorkerError):
            event(worker, job, "progress", completed=done, total=total)
    with pytest.raises(WorkerError):
        event(worker, job, "finish", result={"ok": True}, cleaned=1)
    assert queue.status(site.visit, "safe")[0]["completed"] == 2
    payload = {"evidence": "a" * 10000}
    finish(worker, job, **payload)
    assert queue.result(site.visit, "safe", 0) == payload


def test_restart_discards_queue_and_old_assignments_even_after_worker_reconnects(site, tmp_path):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    identity = enroll(site.base, site.admin, "restart")
    original = WorkerClient(site.base, identity["token"])
    original.check_in(report())
    queue = site.server.jobs
    queue.submit(site.visit, "old", [JobSpec(Needs(1, 1024), {})] * 2)
    old = claim(original)
    start(original, old)
    site.server.shutdown()
    site.server.server_close()
    restarted = make_account_server(tmp_path, 0, offline_demo=True, clock=lambda: site.now)
    threading.Thread(target=restarted.serve_forever, args=(0.02,), daemon=True).start()
    try:
        base = f"http://127.0.0.1:{restarted.server_port}"
        returning = WorkerClient(base, identity["token"])
        assert returning.check_in(report())["cleanup_required"]
        assert returning.check_in(report(clean=True, fresh=True))["ready"]
        with pytest.raises(WorkerError):
            finish(returning, old, stale=True)
        assert not claim(returning)
        fresh = authenticated_visit(restarted, demo_user(base, "alex"))
        from testbed.plugin_ui import RequestError
        with pytest.raises(RequestError):
            restarted.jobs.status(fresh, "old")
    finally:
        restarted.shutdown()
        restarted.server_close()


def test_lost_worker_restores_idle_timer_even_without_open_workspace_or_polling(site):
    import time
    from testbed.pool_jobs import JobSpec, Needs

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "waiting", [JobSpec(Needs(1, 512), {})])
    start(worker, claim(worker))
    site.now = 60
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        timing = site.admin.request("/api/session-time")[1]
        if timing["limit"] == "idle":
            break
        time.sleep(0.05)
    assert timing == {"limit": "idle", "remaining": 1800}
    assert queue.status(site.visit, "waiting")[0]["status"] == "interrupted"


def test_invalid_profiles_duplicate_approval_and_negative_job_indices_are_rejected(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.plugin_ui import RequestError

    queue, worker = site.server.jobs, site.worker
    valid = JobSpec(Needs(1, 1024), {"run": "first"})
    for need in (Needs(0, 1024), Needs(1, -5), Needs(True, 1), Needs(1, None),
                 Needs(1, 512, gpu_mib=-1), Needs(1, 512, cache_bytes=-1)):
        assert queue.availability(need) == "incompatible"
    for bad in (JobSpec(Needs(1, 1024), {}, kind="other"), JobSpec(Needs(1, 1024), {}, timeout=0),
                JobSpec(Needs(1, 1024), {}, timeout=3601), JobSpec(Needs(1, 1024), {}, "trial", 6)):
        with pytest.raises(RequestError):
            queue.submit(site.visit, "campaign", [valid, bad])
    queue.submit(site.visit, "campaign", [valid])
    with pytest.raises(RequestError):
        queue.submit(site.visit, "campaign", [valid])
    for index in (-1, False, 1):
        with pytest.raises(RequestError):
            queue.cancel(site.visit, "campaign", index)
    assert claim(worker)["payload"] == {"run": "first"}
    assert not claim(worker)


def test_cancellation_overrides_pending_reassignment_and_never_queues_a_revoked_visit(site):
    from testbed.pool_jobs import JobSpec, Needs
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    spare = machine(site, "other")
    registered = site.admin.request("/api/admin/pool")[1][0]
    queue.submit(site.visit, "moving", [JobSpec(Needs(1, 512), {})] * 2)
    cancelled, ended = claim(worker), claim(worker)
    assert manage(site.admin, registered, "drain") == 200
    assert event(worker, cancelled, "poll")["stop"]
    queue.cancel(site.visit, "moving", 0)
    event(worker, cancelled, "failure", cleaned=True)
    assert not claim(spare)
    assert site.admin.request("/api/end-session", {})[0] == 200
    event(worker, ended, "failure", cleaned=True)
    assert not claim(spare)


def test_worker_reported_occupancy_limits_new_starts_without_counting_managed_jobs_twice(site):
    from testbed.pool_jobs import JobSpec, Needs

    worker, queue = site.worker, site.server.jobs
    worker.check_in(report(busy=2))
    queue.submit(site.visit, "available", [JobSpec(Needs(1, 512), {})] * 3)
    first, second, third = [claim(worker) for _ in range(3)]
    start(worker, first)
    assert start(worker, second) == {"wait": True}
    worker.check_in(report(busy=1))
    assert "executor" in start(worker, second)
    worker.check_in(report(busy=2))
    assert "executor" in start(worker, third)
    assert queue.availability(Needs(1, 512)) == "busy"


def test_quick_service_restart_invalidates_only_its_own_assignments(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    other = machine(site, "spare")
    queue.submit(site.visit, "restart", [JobSpec(Needs(1, 512), {"n": n}) for n in range(4)])
    old, unaffected, preparing = claim(worker), claim(other), claim(worker)
    start(worker, old)
    start(other, unaffected)
    site.now = 3  # the backend still considers the crashed process healthy
    assert worker.check_in(report(restart=True, clean=True, fresh=True))["ready"]
    with pytest.raises(WorkerError) as late:
        finish(worker, old, stale=True)
    assert late.value.status == 409
    assert finish(other, unaffected, valid=True) == {}
    assert [row["status"] for row in queue.status(site.visit, "restart")] == [
        "interrupted", "complete", "queued", "queued"]
    assert queue.result(site.visit, "restart", 0) is None
    assert claim(worker)["payload"] == {"n": 3}
    retry = claim(other)
    assert retry["payload"] == {"n": 2}
    assert retry["assignment"] != preparing["assignment"]
    with pytest.raises(WorkerError):
        start(worker, preparing)


def test_restart_requires_confirmed_cleanup_and_cannot_override_revocation(site):
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.worker_client import WorkerError
    from test_machine_pool import manage

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "pending", [JobSpec(Needs(1, 512), {})])
    for invalid in ("false", 1, None):
        with pytest.raises(WorkerError) as invalid_flag:
            worker.check_in(report(restart=invalid, clean=True))
        assert invalid_flag.value.status == 400
    reply = worker.check_in(report(restart=True, clean=False))
    assert reply["cleanup_required"] and not reply["ready"]
    assert not claim(worker)
    assert not worker.check_in(report())["ready"]
    assert worker.check_in(report(clean=True, fresh=True))["ready"]
    assert claim(worker)
    registered, = site.admin.request("/api/admin/pool")[1]
    assert manage(site.admin, registered, "revoke") == 200
    with pytest.raises(WorkerError) as rejected:
        worker.check_in(report(restart=True, clean=True, fresh=True))
    assert rejected.value.status == 401


def test_installed_worker_announces_one_restart_after_scope_check(site, installation, runtime):
    import json
    from testbed.model_cache import ModelCache
    from testbed.pool_isolation import LinuxSandbox, worker_instance
    from testbed.pool_jobs import JobSpec, Needs
    from testbed.pool_worker import Worker
    from testbed.worker_client import WorkerError

    queue, worker = site.server.jobs, site.worker
    queue.submit(site.visit, "before-crash", [JobSpec(Needs(1, 512), {})])
    old = claim(worker)
    start(worker, old)
    before, = site.admin.request("/api/admin/pool")[1]
    with worker_instance(installation) as instance:
        (runtime / "containers").write_text(json.dumps({"a" * 64: {
            "label": instance, "image": IMAGE, "name": f"robot-worker-{instance}-" + "1" * 32}}))
        host = Worker(worker, ModelCache(runtime.resolve() / "cache"), LinuxSandbox(IMAGE, instance=instance),
                      cpu=8, ram_mib=4096, gpu_mib=[])
        stop = threading.Event()
        stop.set()  # startup and shutdown check-ins only
        host.serve(stop)
    after, = site.admin.request("/api/admin/pool")[1]
    assert after["generation"] == before["generation"] + 1
    assert after["ready"] and after["report"]["clean"] and not after["cleanup_required"]
    assert (runtime / "containers").read_text() == "{}"
    with pytest.raises(WorkerError) as stale:
        finish(worker, old, stale=True)
    assert stale.value.status == 409

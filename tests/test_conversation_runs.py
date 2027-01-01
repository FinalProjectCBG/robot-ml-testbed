"""Private run history through Workspace, account HTTP and the offline worker protocol."""
import time

import pytest

from test_account_access import account_site, demo_user, start_demo  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_conversation_history import LIST
from test_machine_pool import check_in
from test_pool_workspace import approval, lab, selection  # noqa: F401
from test_workspace_chat import agent, isolated_home  # noqa: F401


def test_approval_keeps_the_exact_partial_proposal_after_editing(lab):
    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    setup = selection(owner, environments=["long-arm", "three-joint-arm"])
    status, preview = owner.request("/api/campaign", setup)
    assert status == 200 and preview["partial"] and preview["pairs"][1]["reason"]
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    before = time.time()
    assert owner.request("/api/approve", dict(approval(preview), partial=True))[0] == 202
    after = time.time()
    edited = dict(setup, environments=["default"])
    assert owner.request("/api/campaign", edited)[0] == 200
    second = demo_user(base)
    reopened = second.request(path + "/open", {})[1]
    assert reopened["draft"] == edited
    run, = reopened["runs"]
    assert run["id"] == preview["id"] and run["status"] == "queued"
    assert before <= run["approved_at"] <= after
    assert run["approved_by"] == "maya"
    assert run["url"] == path + "/runs/" + run["id"]
    assert admin.request(run["url"])[0] == 404
    saved = second.request(run["url"])[1]
    assert saved["proposal"] == preview
    assert saved["selection"] == setup
    child, = saved["results"]
    assert child["preset"]["id"] == "long-arm"
    assert child["status"] == "queued" and child["index"] == 0
    assert second.request("/api/approve", dict(approval(preview), partial=True))[0] == 409


def test_restart_keeps_progress_but_interrupts_unfinished_work(start_demo, tmp_path):
    from test_account_decisions import first_admin
    from test_conversation_history import campaign
    from test_machine_pool import enroll
    from test_plugin_models import upload
    from test_pool_jobs import claim, event, start
    from testbed.worker_client import WorkerClient

    base = start_demo()
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    preview = owner.request("/api/campaign", campaign(upload(owner)[1]))[1]
    assert owner.request("/api/approve", approval(preview))[0] == 202
    job = claim(client)
    start(client, job)
    assert event(client, job, "progress", completed=1, total=2)["stop"] is False
    other = demo_user(base, "alex")
    item, = other.request(LIST)[1]
    path = LIST + "/" + item["id"]
    run, = other.request(path)[1]["runs"]
    assert run["status"] == "running"
    row, = other.request(run["url"])[1]["results"]
    assert row["completed"] == 1 and row["total"] == 2 and row["reuse"] == "private"
    assert other.request("/api/runs/" + preview["id"] + "/cancel", {})[0] == 404

    base = start_demo()
    again = demo_user(base, "alex")
    assert again.request(path)[1]["runs"][0]["status"] == "interrupted"
    row, = again.request(run["url"])[1]["results"]
    assert row["status"] == "interrupted" and "unscored" in row["reason"]
    assert row["completed"] == 1 and row["total"] == 2 and "report" not in row
    assert again.request("/api/approve", approval(preview))[0] == 409
    assert again.request(LIST + "/storage")[1]["used"] < 100_000
    check_in(base, identity, simulators=["mujoco"], clean=True, fresh=True)
    assert claim(WorkerClient(base, identity["token"])) == {}


def test_worker_finish_alone_saves_the_report_log_and_playable_replay(start_demo, tmp_path):
    from test_account_decisions import first_admin
    from test_conversation_history import campaign
    from test_machine_pool import enroll
    from test_plugin_models import SHA, upload
    from test_pool_jobs import claim, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient

    base = start_demo()
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    model = upload(owner)[1]
    setup = dict(campaign(model), environments=["default", "long-arm"])
    ticket = launch(owner, setup)
    job = claim(client)
    start(client, job)
    assert finish(client, job, **evidence(job)) == {}
    # No run status request or logout before the real backend process stops.
    again = demo_user(start_demo(), "alex")
    item, = again.request(LIST)[1]
    run, = again.request(LIST + "/" + item["id"] + "/open", {})[1]["runs"]
    assert run["id"] == ticket and run["status"] == "partial"
    assert again.request("/api/runs/" + ticket)[0] == 404
    saved = again.request(run["url"])[1]
    done, stopped = saved["results"]
    assert stopped["status"] == "interrupted" and "report" not in stopped
    assert done["status"] == "complete" and done["completed"] == done["total"] == 2
    assert done["report"]["scenarios"][0]["outcome"] == "pass"
    status, report = again.request(done["report_url"])
    assert status == 200 and SHA in report and "sensor-offset" in report
    status, log = again.request(done["report"]["baseline"]["log_url"])
    assert status == 200 and len(log.splitlines()) == 120
    assert "Private bench" not in str(saved) + report + log
    status, replay = again.request(done["replay_url"])
    assert status == 200 and len(replay["steps-1.jsonl"]["steps"]) == 120
    assert 20_000 < again.request(LIST + "/storage")[1]["used"] < 500_000


def evidence(job):
    import threading
    from worker_fixture import ScriptedBox

    return ScriptedBox().run(job["payload"]["request"], {}, plugins=[], cpus=1, memory_mib=1024,
                             gpu=None, timeout=30, cancel=threading.Event(), progress=lambda *_: None)


@pytest.mark.parametrize("cause", ["signout", "expiry", "suspension"])
def test_losing_access_preserves_completed_jobs_and_only_interrupts_the_rest(account_site, tmp_path, cause):
    from test_account_decisions import account, decision, first_admin, pending
    from test_conversation_history import campaign
    from test_machine_pool import enroll
    from test_plugin_models import upload
    from test_pool_jobs import claim, event, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient, WorkerError

    now = [0]
    base = account_site(offline_demo=True, clock=lambda: now[0])
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    identity = enroll(base, admin)
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    setup = dict(campaign(upload(owner)[1]), environments=["default", "long-arm"])
    ticket = launch(owner, setup)
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    first = claim(client)
    start(client, first)
    assert finish(client, first, **evidence(first)) == {}
    next_job = claim(client)
    start(client, next_job)
    event(client, next_job, "progress", completed=1, total=2)
    progress, = owner.request(LIST)[1]
    assert progress["status"] == "running"
    assert (progress["completed"], progress["total"]) == (3, 4)
    if cause == "signout":
        assert owner.request("/api/end-session", {})[0] == 200
    elif cause == "expiry":
        now[0] = 28_800
    else:
        assert admin.request("/api/admin/accounts", decision(account(admin), "suspend"))[0] == 200
        assert demo_user(base).request(path)[0] == 403
        assert admin.request("/api/admin/accounts", decision(account(admin), "reinstate"))[0] == 200
    assert owner.request(path)[0] == 401
    again = demo_user(base)
    run, = again.request(path)[1]["runs"]
    assert run["id"] == ticket and run["status"] == "partial"
    done, stopped = again.request(run["url"])[1]["results"]
    assert stopped["status"] == "interrupted" and stopped["completed"] == 1
    assert "unscored" in stopped["reason"] and "report" not in stopped
    assert again.request(done["report_url"])[0] == 200
    assert again.request(run["url"] + "/2/report")[0] == 404
    with pytest.raises(WorkerError):
        finish(client, next_job, **evidence(next_job))


def test_preapproval_delete_confirmation_cannot_remove_a_new_run_and_its_evidence(lab):
    from test_conversation_history import campaign
    from test_plugin_models import upload
    from test_pool_jobs import claim, finish, start
    from testbed.worker_client import WorkerClient

    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    preview = owner.request("/api/campaign", campaign(upload(owner)[1]))[1]
    other = demo_user(base)
    item, = other.request(LIST)[1]
    path = LIST + "/" + item["id"]
    opened = other.request(path + "/open", {})[1]
    assert opened["runs"] == []
    confirmation = {"revision": opened["revision"], "confirm": True}

    assert owner.request("/api/approve", approval(preview))[0] == 202
    job = claim(client)
    start(client, job)
    assert finish(client, job, **evidence(job)) == {}
    run, = owner.request(path)[1]["runs"]
    assert run["id"] == preview["id"] and run["status"] == "complete"
    row, = owner.request(run["url"])[1]["results"]
    links = [path, run["url"], row["report_url"], row["replay_url"], row["report"]["baseline"]["log_url"]]
    status, error = other.request(path + "/delete", confirmation)
    assert status == 409 and "refresh" in error["error"].lower()
    for url in links:
        assert owner.request(url)[0] == 200
        assert admin.request(url)[0] == 404

    current = other.request(path + "/open", {})[1]
    assert current["runs"] == [run]
    assert other.request(path + "/delete", {"revision": current["revision"], "confirm": True})[0] == 200
    assert all(owner.request(url)[0] == 404 for url in links)


def test_delete_waits_for_cleanup_then_revokes_visit_and_account_links_on_every_listener(lab, account_site):
    from test_pool_jobs import claim, event, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient

    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    ticket = launch(owner, selection(owner, environments=["default", "long-arm"]))
    visit = "/api/runs/" + ticket
    first = claim(client)
    start(client, first, "fetched")
    assert finish(client, first, **evidence(first)) == {}
    item, = owner.request(LIST)[1]
    path = LIST + "/" + item["id"]
    saved = path + "/runs/" + ticket
    links = [visit, saved]
    for target in (visit, saved):
        row = owner.request(target)[1]["results"][0]
        links.extend([row["report_url"], row["replay_url"], row["report"]["baseline"]["log_url"]])
        assert all(owner.request(url)[0] == 200 for url in links)
        assert owner.request(target + "/1/../1/report")[0] == 404
        assert owner.request(target + "/1/log-0?file=anything")[0] == 404
    for url in links:
        assert admin.request(url)[0] == 404

    next_job = claim(client)
    start(client, next_job, "fetched")
    other = demo_user(account_site(offline_demo=True))
    confirm = {"confirm": True, "revision": item["revision"]}
    assert other.request(path + "/delete", confirm)[0] == 409
    assert owner.request(visit + "/cancel", {"index": 1})[0] == 202
    assert other.request(saved)[1]["status"] == "stopping"
    assert other.request(path + "/delete", confirm)[0] == 409
    event(client, next_job, "failure", cleaned=True)
    result = other.request(saved)[1]
    assert result["status"] == "partial" and result["results"][1]["status"] == "cancelled"
    assert "unscored" in result["results"][1]["reason"]
    assert other.request(path + "/delete", confirm)[0] == 200
    assert owner.request(LIST + "/storage")[1]["used"] == 0
    for url in links:
        assert owner.request(url)[0] == other.request(url)[0] == 404


def test_browser_reopens_the_latest_result_and_can_play_and_download_an_earlier_run(lab, browser_workspace):
    from playwright.sync_api import expect
    from test_conversation_history import campaign
    from test_plugin_models import upload
    from test_pool_jobs import claim, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient

    base, _, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    model = upload(owner)[1]
    tickets = []
    for scenario in ("sensor-offset", "sensor-noise"):
        tickets.append(launch(owner, dict(campaign(model), attacks=[scenario])))
        job = claim(client)
        start(client, job)
        assert finish(client, job, **evidence(job)) == {}
    assert owner.request("/api/end-session", {})[0] == 200

    page = browser_workspace(base)
    page.get_by_role("button", name="Reach.npz · Simulator task").click()
    panel = page.get_by_role("region", name="Test details")
    picker = panel.get_by_label("Run history")
    expect(picker).to_have_value(tickets[1])
    expect(panel.get_by_role("table")).to_contain_text("sensor-noise")
    expect(panel).to_contain_text("Approved by maya")
    picker.select_option(tickets[0])
    expect(panel.get_by_role("table")).to_contain_text("sensor-offset")
    panel.get_by_text("Approval details", exact=True).click()
    expect(panel).to_contain_text("sensor-offset")
    expect(panel).to_contain_text(model["sha256"])
    expect(panel.get_by_role("button", name="Approve and run")).not_to_be_visible()
    panel.get_by_role("button", name="Replay").click()
    expect(panel.locator("robot-replay")).to_be_visible()
    expect(panel.get_by_label("Recorded step")).to_have_attribute("max", "119")
    for name, expected in [("Report", "sensor-offset"), ("Step log", "true_positions")]:
        link = panel.get_by_role("link", name=name).first
        assert link.get_attribute("href").startswith(LIST + "/")
        with page.expect_download() as receipt:
            link.click()
        assert expected in receipt.value.path().read_text()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("button", name="New chat").click()
    expect(panel).not_to_be_visible()


def test_chat_question_preserves_the_reviewed_work_until_approval(account_site, tmp_path, agent):
    from test_account_decisions import first_admin
    from test_conversation_history import campaign
    from test_machine_pool import enroll
    from test_plugin_models import upload
    from test_workspace_chat import ask

    base = account_site(offline_demo=True, llm_config=agent.config)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    model = upload(owner)[1]
    ask(owner, upload=model["id"])
    agent.answer = {"simulator": "mujoco", "environments": ["default"],
                    "tasks": ["default"], "attacks": ["sensor-offset"]}
    preview = ask(owner, "MuJoCo, default environment and task, with sensor-offset")["proposal"]
    agent.answer = {"intent": "answer", "answer": "Sensor offset changes the perceived joint position."}
    assert ask(owner, "What is sensor offset?")["preserve"]
    assert owner.request("/api/approve", approval(preview))[0] == 202
    item, = owner.request(LIST)[1]
    url = LIST + "/" + item["id"] + "/runs/" + preview["id"]
    saved = owner.request(url)[1]
    assert saved["proposal"] == preview and saved["selection"] == campaign(model)


def test_reopened_run_shows_progress_without_borrowing_control_from_its_owner(lab, browser_workspace):
    from playwright.sync_api import expect
    from test_conversation_history import campaign
    from test_plugin_models import upload
    from test_pool_jobs import claim, event, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient

    base, _, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    launch(owner, campaign(upload(owner)[1]))
    job = claim(client)
    start(client, job)
    event(client, job, "progress", completed=1, total=2)
    page = browser_workspace(base)
    page.get_by_role("button", name="Reach.npz · Simulator task").click()
    panel = page.get_by_role("region", name="Test details")
    expect(panel).to_contain_text("1 of 2")
    expect(panel.get_by_role("button", name="Cancel run")).not_to_be_visible()
    expect(panel.get_by_role("button", name="Cancel job")).not_to_be_visible()
    expect(panel).not_to_contain_text("left in session")
    assert finish(client, job, **evidence(job)) == {}
    expect(panel.get_by_role("link", name="Report")).to_be_visible()


def test_saved_evidence_opens_without_the_original_plugins_or_operator_code(lab, tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path
    from test_pool_jobs import claim, finish, start
    from test_pool_workspace import launch
    from testbed.worker_client import WorkerClient

    base, _, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    ticket = launch(owner, selection(owner))
    client = WorkerClient(base, identity["token"])
    job = claim(client)
    start(client, job, "fetched")
    assert finish(client, job, **evidence(job)) == {}
    item, = owner.request(LIST)[1]
    assert owner.request("/api/end-session", {})[0] == 200

    # A fresh copy without the original model types, simulator or test plugins.
    repo = Path(__file__).resolve().parents[1]
    site = tmp_path / "empty-catalog"
    shutil.copytree(repo / "testbed", site / "testbed")
    (site / "scripts").mkdir()
    shutil.copy(repo / "scripts/account_ui.py", site / "scripts")
    backend = site / "llm_backends" / "operator"
    backend.mkdir(parents=True)
    (backend / "manifest.json").write_text(
        '{"name":"operator","description":"lab","module":"backend.py","settings":[],"requires_key":false}')
    marker = tmp_path / "operator-loaded"
    (backend / "backend.py").write_text(f"open({str(marker)!r}, 'w').close()")
    args = [sys.executable, "-u", "scripts/account_ui.py", "--offline-demo", "--state-dir", str(tmp_path), "--port", "0"]
    with subprocess.Popen(args, cwd=site, stdout=subprocess.PIPE, text=True) as listener:
        try:
            again = demo_user(listener.stdout.readline().split()[3])
            run, = again.request(LIST + "/" + item["id"] + "/open", {})[1]["runs"]
            assert run["id"] == ticket
            done, = again.request(run["url"])[1]["results"]
            assert "sensor-offset" in again.request(done["report_url"])[1]
            assert len(again.request(done["replay_url"])[1]["steps-1.jsonl"]["steps"]) == 120
            assert not marker.exists()
        finally:
            listener.terminate()

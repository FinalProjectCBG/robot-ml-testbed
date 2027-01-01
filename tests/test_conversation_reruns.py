"""Active conversations and reruns through authenticated Workspace and offline workers."""
from test_account_access import account_site, demo_user  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_conversation_history import LIST, campaign
from test_conversation_runs import evidence
from test_machine_pool import check_in
from test_plugin_models import upload
from test_pool_jobs import claim, event, finish, start
from test_pool_workspace import approval, lab, launch, selection  # noqa: F401
from test_workspace_chat import agent, ask, isolated_home  # noqa: F401
from testbed.worker_client import WorkerClient


def test_two_chats_share_the_accounts_turn_and_only_the_approving_session_can_stop_them(lab):
    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    first = launch(owner, campaign(upload(owner)[1]))
    assert owner.request("/api/new-run", {})[0] == 200
    other = campaign(upload(owner, name="Next.npz")[1])
    second = launch(owner, dict(other, attacks=["sensor-noise"]))
    launch(admin, dict(campaign(upload(admin)[1]), environments=["long-arm"]))

    job = claim(worker)
    assert job["payload"]["request"]["scenarios"] == ["sensor-offset"]
    start(worker, job)
    observer = demo_user(base)
    assert len(observer.request(LIST)[1]) == 2
    for ticket, status in [(first, "running"), (second, "queued")]:
        url = "/api/runs/" + ticket
        assert observer.request(url + "/cancel", {})[0] == 404
        assert owner.request(url)[1]["status"] == status
    assert finish(worker, job, **evidence(job)) == {}
    # The other account gets its turn before the owner's second conversation.
    job = claim(worker)
    assert job["payload"]["request"]["scene"] == "long-arm"
    start(worker, job)
    assert finish(worker, job, **evidence(job)) == {}
    job = claim(worker)
    assert job["payload"]["request"]["scenarios"] == ["sensor-noise"]
    start(worker, job)
    assert owner.request("/api/runs/" + second + "/cancel", {})[0] == 202
    assert event(worker, job, "poll")["stop"]
    event(worker, job, "failure", cleaned=True)
    assert owner.request("/api/runs/" + first)[1]["status"] == "complete"


def test_sidebar_tracks_the_other_chat_and_switching_restores_its_controls(lab, browser_workspace):
    from playwright.sync_api import expect
    from test_plugin_models import POLICY

    base, _, _, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    page = browser_workspace(base)
    sidebar = page.get_by_role("complementary", name="Conversations")
    panel = page.get_by_role("region", name="Test details")

    def run(name, attack):
        expect(page.locator("#upload-model")).to_be_enabled()
        page.locator("#upload-model").set_input_files(
            {"name": name, "mimeType": "application/octet-stream", "buffer": POLICY.read_bytes()})
        expect(page.locator("#review-test")).to_be_enabled()
        page.locator("#simulator").select_option("mujoco")
        page.locator("#attack").select_option(attack)
        page.locator("#review-test").click()
        page.get_by_role("button", name="Approve and run").click()
        expect(panel.get_by_role("button", name="Cancel run")).to_be_visible()
        return sidebar.get_by_role("button", name=name)

    first = run("First.npz", "sensor-offset")
    with page.expect_navigation():
        sidebar.get_by_role("button", name="New chat").click()
    expect(panel).not_to_be_visible()
    second = run("Second.npz", "sensor-noise")
    expect(second).to_contain_text("Queued")
    job = claim(worker)
    start(worker, job)
    event(worker, job, "progress", completed=1, total=2)
    expect(first).to_contain_text("Running · 1 of 2")
    expect(second).to_contain_text("Queued")
    first.click()
    expect(panel).to_contain_text("1 of 2")
    expect(panel.get_by_role("button", name="Cancel run")).to_be_visible()
    # The previous run's cancel controls must become inaccessible on click,
    # even while the next conversation is still loading over a slow connection.
    waiting = []
    page.route("**/api/conversations/*/open", lambda route: waiting.append(route), times=1)
    with page.expect_request("**/api/conversations/*/open"):
        second.click()
    try:
        expect(page.get_by_role("button", name="Cancel run")).not_to_be_visible()
        expect(page.get_by_role("button", name="Cancel job")).not_to_be_visible()
    finally:
        waiting[0].continue_()
    panel.get_by_role("button", name="Cancel run").click()
    expect(panel).to_contain_text("Cancelled")
    assert not event(worker, job, "poll")["stop"]
    assert finish(worker, job, **evidence(job)) == {}
    expect(first).not_to_contain_text("Running")
    first.click()
    expect(panel.get_by_role("table")).to_contain_text("sensor-offset")



def finished_run(owner, worker, setup, reuse="private"):
    ticket = launch(owner, setup)
    job = claim(worker)
    start(worker, job, reuse)
    assert finish(worker, job, **evidence(job)) == {}
    item, = owner.request(LIST)[1]
    return LIST + "/" + item["id"], ticket


def test_rerun_of_an_earlier_setup_restores_its_model_and_requires_a_new_approval(lab):
    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    original = campaign(upload(owner)[1])
    path, ticket = finished_run(owner, worker, original)
    url = path + "/runs/" + ticket
    saved = owner.request(url)[1]
    assert owner.request("/api/campaign", selection(owner, attacks=["sensor-noise"]))[0] == 200
    assert owner.request("/api/end-session", {})[0] == 200
    again = demo_user(base)
    assert again.request(path + "/open", {})[1]["draft"]["attacks"] == ["sensor-noise"]
    assert admin.request("/api/rerun", {"id": ticket})[0] == 404
    assert again.request("/api/rerun", {"id": ticket, "attacks": ["sensor-noise"]})[0] == 400
    status, proposal = again.request("/api/rerun", {"id": ticket})
    assert status == 200
    assert proposal["id"] != ticket and proposal["digest"] == saved["proposal"]["digest"]
    assert proposal["scenarios"] == ["sensor-offset"]
    assert again.request(path)[1]["draft"] == original
    assert again.request("/api/approve", approval(saved["proposal"]))[0] == 409
    assert claim(worker) == {}
    assert again.request("/api/approve", approval(proposal))[0] == 202
    assert again.request("/api/approve", approval(proposal))[0] == 409
    assert claim(worker)["payload"]["request"]["scenarios"] == ["sensor-offset"]
    assert again.request(url)[1] == saved



def test_a_moved_public_branch_never_replaces_a_missing_pin_even_on_manual_review(account_site, tmp_path):
    from test_account_decisions import first_admin
    from test_machine_pool import enroll
    from worker_fixture import REVISION, metadata

    available = True
    requests = []

    def source(url):
        requests.append(url)
        if "/revision/" in url:
            if not available:
                raise OSError
            return metadata(url)
        return dict(metadata(url), sha="b" * 40) if moved else metadata(url)

    moved = False
    base = account_site(offline_demo=True, model_metadata=source)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    setup = selection(owner)
    path, ticket = finished_run(owner, worker, setup, "fetched")
    saved = owner.request(path + "/runs/" + ticket)[1]
    moved = True
    requests.clear()
    status, fresh = owner.request("/api/rerun", {"id": ticket})
    assert status == 200 and fresh["model"]["manifest"]["revision"] == REVISION
    assert requests and all("/revision/" + REVISION in url for url in requests)
    available = False
    for endpoint, body in [("/api/rerun", {"id": ticket}), ("/api/campaign", setup)]:
        status, error = owner.request(endpoint, body)
        assert status == 409 and "model" in error["error"].lower() and "replacement" in error["error"].lower()
        assert owner.request("/api/approve", approval(fresh))[0] == 409
    assert all("/revision/" + REVISION in url for url in requests)
    assert claim(worker) == {}
    assert "sensor-offset" in owner.request(saved["results"][0]["report_url"])[1]
    assert owner.request(path)[1]["draft"] == setup



def test_changed_environment_requires_an_explicit_replacement_before_review(lab, tmp_path):
    from test_plugin_simulators import preset

    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mock-sim"])
    worker = WorkerClient(base, identity["token"])

    def publish(item):
        code, review = admin.request("/api/plugins/environment", item)
        assert code == 200
        assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
        return tmp_path / "demo-catalog" / "environment_presets" / (review["digest"] + ".json")

    initial = preset(simulator="mock-sim")
    before = publish(initial)
    setup = dict(campaign(upload(owner)[1], "mock-sim"), environments=["east"])
    path, ticket = finished_run(owner, worker, setup)
    before.rename(tmp_path / "retired.json")
    publish(dict(initial, options={"target": [-1, 0.5]}))
    for endpoint, body in [("/api/rerun", {"id": ticket}), ("/api/campaign", setup)]:
        status, error = owner.request(endpoint, body)
        assert status == 409
        assert "environment" in error["error"].lower() and "replacement" in error["error"].lower()
    assert claim(worker) == {}
    assert owner.request("/api/campaign", dict(setup, environments=["default"]))[0] == 200
    old = owner.request(path + "/runs/" + ticket)[1]
    assert old["proposal"]["preset"]["options"] == {"target": [1, -0.5]}



def test_clean_reference_is_rechecked_even_when_the_tested_policy_is_private(account_site, tmp_path):
    from test_account_decisions import first_admin
    from test_machine_pool import enroll
    from test_workspace_references import POISONED
    from worker_fixture import LINK, REVISION, metadata

    public = True

    def reference(url):
        return dict(metadata(url), private=not public)

    pairing = dict(name="Clean reach", for_sha256="777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813",
                   link=LINK + "/blob/" + REVISION + "/arm.npz", tolerance=0.2)
    base = account_site(offline_demo=True, model_metadata=reference, pool_profiles={"references": [pairing]})
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mock-sim"])
    worker = WorkerClient(base, identity["token"])
    subject = upload(owner, POISONED.read_bytes())[1]
    setup = dict(campaign(subject, "mock-sim"), attacks=["poisoned-weights"], references={subject["id"]: "Clean reach"})
    path, ticket = finished_run(owner, worker, setup)
    public = False
    status, error = owner.request("/api/rerun", {"id": ticket})
    assert status == 409 and "reference" in error["error"].lower() and "Clean reach" in error["error"]
    assert "replacement" in error["error"].lower()
    assert claim(worker) == {}
    saved = owner.request(path + "/runs/" + ticket)[1]
    assert "Clean reach" in owner.request(saved["results"][0]["report_url"])[1]



def test_review_rerun_uses_the_selected_run_not_the_latest_draft_in_chrome(lab, browser_workspace):
    from playwright.sync_api import expect

    base, _, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    path, ticket = finished_run(owner, worker, campaign(upload(owner)[1]))
    setup = selection(owner, attacks=["sensor-noise"])
    finished_run(owner, worker, setup, "fetched")
    page = browser_workspace(base)
    page.get_by_role("button", name="lab/arm · Simulator task").click()
    panel = page.get_by_role("region", name="Test details")
    expect(panel.get_by_role("table")).to_contain_text("sensor-noise")
    panel.get_by_label("Run history").select_option(ticket)
    expect(panel.get_by_role("table")).to_contain_text("sensor-offset")
    panel.get_by_role("button", name="Review rerun").click()
    expect(page.locator("#review-model")).to_contain_text("Reach.npz")
    expect(page.locator("#review-scenarios")).to_contain_text("sensor-offset")
    expect(page.locator("#environment")).to_have_value("default")
    expect(page.locator("#attack")).to_have_value("sensor-offset")
    assert claim(worker) == {}
    panel.get_by_role("button", name="Approve and run").click()
    expect(panel.get_by_role("button", name="Cancel run")).to_be_visible()
    assert claim(worker)["payload"]["request"]["scenarios"] == ["sensor-offset"]
    assert len(owner.request(path)[1]["runs"]) == 3



def test_a_missing_saved_environment_does_not_default_to_another_in_chrome(lab, tmp_path, browser_workspace):
    from playwright.sync_api import expect
    from test_plugin_simulators import preset

    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mock-sim"])
    worker = WorkerClient(base, identity["token"])
    code, review = admin.request("/api/plugins/environment", preset(simulator="mock-sim"))
    assert code == 200
    assert admin.request("/api/plugins/enable", {"digest": review["digest"]})[0] == 201
    setup = dict(campaign(upload(owner)[1], "mock-sim"), environments=["east"])
    finished_run(owner, worker, setup)
    (tmp_path / "demo-catalog" / "environment_presets" / (review["digest"] + ".json")).rename(tmp_path / "retired.json")
    page = browser_workspace(base)
    page.get_by_role("button", name="Reach.npz · Simulator task").click()
    panel = page.get_by_role("region", name="Test details")
    expect(panel.get_by_role("link", name="Report")).to_be_visible()
    expect(page.locator("#environment")).to_have_value("east")
    expect(page.locator("#environment-conflict")).to_contain_text("replacement")
    expect(page.locator("#review-test")).to_be_disabled()
    panel.get_by_role("button", name="Review rerun").click()
    expect(page.locator("#run-note")).to_contain_text("replacement")
    expect(panel.get_by_role("link", name="Report")).to_be_visible()
    expect(panel.get_by_role("button", name="Approve and run")).not_to_be_visible()
    page.locator("#environment").select_option("default")
    page.locator("#review-test").click()
    expect(panel.get_by_role("button", name="Approve and run")).to_be_enabled()
    assert claim(worker) == {}



def test_rerun_explains_lost_worker_capabilities_and_rechecks_at_approval(lab):
    from test_machine_pool import manage

    base, admin, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    path, ticket = finished_run(owner, worker, campaign(upload(owner)[1]))
    status, proposal = owner.request("/api/rerun", {"id": ticket})
    assert status == 200
    assert manage(admin, identity, "revoke") == 200
    assert owner.request("/api/approve", approval(proposal))[0] == 409
    status, error = owner.request("/api/rerun", {"id": ticket})
    assert status == 409 and "Testing is unavailable" in error["error"]
    assert "worker" not in error["error"].lower() and "Private bench" not in error["error"]
    assert len(owner.request(path)[1]["runs"]) == 1



def test_chat_repeat_reports_changed_scenario_code_and_keeps_saved_results(account_site, tmp_path, monkeypatch, agent):
    from pathlib import Path
    from test_account_decisions import first_admin
    from test_machine_pool import enroll
    from testbed import plugins

    source = Path(plugins.__file__).read_bytes()
    plugin_file = tmp_path / "plugins.py"
    plugin_file.write_bytes(source)
    monkeypatch.setattr(plugins, "__file__", str(plugin_file))
    base = account_site(offline_demo=True, llm_config=agent.config)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    path, ticket = finished_run(owner, worker, campaign(upload(owner)[1]))
    changed = source.replace(b"adversarial-input", b"adversarial-Input")
    assert changed != source
    plugin_file.write_bytes(changed)
    agent.answer = {"intent": "repeat"}
    turn = ask(owner, "Run that test again")
    assert turn["proposal"] is None
    assert "scenario" in turn["reply"].lower() and "replacement" in turn["reply"].lower()
    assert claim(worker) == {}
    assert owner.request(path + "/runs/" + ticket)[1]["results"][0]["status"] == "complete"



def test_an_already_open_second_session_notices_new_progress_without_picking_up_control(lab, browser_workspace):
    from playwright.sync_api import expect

    base, _, owner, identity = lab
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    page = browser_workspace(base)
    sidebar = page.get_by_role("complementary", name="Conversations")
    expect(sidebar).to_contain_text("No saved conversations")
    launch(owner, campaign(upload(owner)[1]))
    job = claim(worker)
    start(worker, job)
    event(worker, job, "progress", completed=1, total=2)
    entry = sidebar.get_by_role("button", name="Reach.npz")
    expect(entry).to_contain_text("Running · 1 of 2", timeout=7000)
    expect(sidebar).not_to_contain_text("No saved conversations")
    entry.click()
    expect(page.locator("#comparison")).to_contain_text("1 of 2")
    expect(page.get_by_role("button", name="Cancel run")).not_to_be_visible()


def test_manual_review_of_all_scenarios_checks_the_plugins_approved_through_chat(
        account_site, tmp_path, monkeypatch, agent):
    from pathlib import Path
    from test_account_decisions import first_admin
    from test_machine_pool import enroll
    from testbed import plugins

    original = Path(plugins.__file__).read_bytes()
    plugin = tmp_path / "plugins.py"
    plugin.write_bytes(original)
    monkeypatch.setattr(plugins, "__file__", str(plugin))
    base = account_site(offline_demo=True, llm_config=agent.config)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    model = upload(owner)[1]
    agent.answer = dict(campaign(model), attacks="all scenarios")
    proposal = ask(owner, "Test Reach.npz in MuJoCo with all scenarios on the default task and environment")["proposal"]
    assert owner.request("/api/approve", dict(approval(proposal), partial=True))[0] == 202
    assert owner.request("/api/runs/" + proposal["id"] + "/cancel", {})[0] == 202

    item, = owner.request(LIST)[1]
    again = demo_user(base, "alex")
    assert again.request(LIST + "/" + item["id"] + "/open", {})[0] == 200
    manual = dict(campaign(model), attacks="all")
    code, review = again.request("/api/propose", manual)
    assert code == 200 and review["id"] != proposal["id"] and review["scenarios"] == proposal["scenarios"]
    plugin.write_bytes(original.replace(b"adversarial-input", b"adversarial-Input"))
    code, error = again.request("/api/propose", manual)
    assert code == 409
    assert "plugin" in error["error"] and "replacement" in error["error"]
    assert again.request("/api/approve", dict(approval(review), partial=True))[0] == 409
    assert claim(WorkerClient(base, identity["token"])) == {}


def test_manual_review_checks_changed_plugins_even_with_an_unused_default_reference(
        account_site, tmp_path, monkeypatch):
    from pathlib import Path
    from test_account_decisions import first_admin
    from test_machine_pool import enroll
    from test_workspace_references import POISONED
    from testbed import plugins
    from worker_fixture import LINK, REVISION, metadata

    original = Path(plugins.__file__).read_bytes()
    plugin = tmp_path / "plugins.py"
    plugin.write_bytes(original)
    monkeypatch.setattr(plugins, "__file__", str(plugin))
    reference = dict(name="Clean reach", for_sha256="777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813",
                     link=LINK + "/blob/" + REVISION + "/arm.npz", tolerance=0.2)
    base = account_site(offline_demo=True, model_metadata=metadata, pool_profiles={"references": [reference]})
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner)
    check_in(base, identity, simulators=["mujoco"])
    worker = WorkerClient(base, identity["token"])
    model = upload(owner, POISONED.read_bytes())[1]
    setup = dict(campaign(model), references={model["id"]: "Clean reach"})
    path, ticket = finished_run(owner, worker, setup)
    assert "references" not in owner.request(path)[1]["draft"]
    plugin.write_bytes(original.replace(b"adversarial-input", b"adversarial-Input"))
    status, error = owner.request("/api/campaign", setup)
    assert status == 409
    assert "plugin" in error["error"] and "replacement" in error["error"]
    assert owner.request(path + "/runs/" + ticket)[1]["status"] == "complete"
    assert owner.request("/api/campaign", dict(setup, attacks=["sensor-noise"]))[0] == 200
    assert claim(worker) == {}

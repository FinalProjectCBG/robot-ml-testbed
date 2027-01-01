"""Saved model inputs and bounded history through authenticated Workspace and worker HTTP."""
from test_account_access import account_site, demo_user  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_account_decisions import first_admin
from test_conversation_history import LIST, campaign
from test_machine_pool import enroll
from test_plugin_models import POLICY, SHA, upload
from test_pool_workspace import launch, wait_for
from test_workspace_chat import CHAT, agent, isolated_home  # noqa: F401
from worker_fixture import ScriptedBox, worker


def test_open_after_signout_runs_the_same_private_upload(account_site, tmp_path):
    admin = first_admin(account_site(offline_demo=True), tmp_path)
    model = upload(admin)[1]
    setup = campaign(model)
    assert admin.request("/api/campaign", setup)[0] == 200
    item, = admin.request(LIST)[1]
    assert admin.request("/api/end-session", {})[0] == 200
    base = account_site(offline_demo=True)
    again = demo_user(base, "alex")
    assert again.request("/api/models") == (200, [])
    opened = again.request(LIST + "/" + item["id"] + "/open", {})[1]
    assert opened["draft"] == setup
    assert again.request("/api/models") == (200, [model])
    identity = enroll(base, again, "Private bench")
    box = ScriptedBox()
    with worker(base, identity, tmp_path.resolve() / "cache", box):
        ticket = launch(again, setup)
        state = wait_for(again, ticket, lambda s: s["status"] == "complete")
        assert state["results"][0]["reuse"] == "private"
        assert box.calls[0][1] == {"model/policy.npz": (POLICY.read_bytes(), SHA)}


def test_reopen_keeps_the_public_checkpoint_and_link_until_explicit_update(account_site, tmp_path):
    from test_account_model_links import HF, LINK, METADATA, SHA

    url = LINK + "/blob/main/policies/arm.npz"
    sources = {METADATA + "/revision/main?blobs=true": HF}
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    owner = first_admin(base, tmp_path)
    pinned = owner.request("/api/model-links", {"link": url})[1]["model"]
    item, = owner.request(LIST)[1]
    owner.request("/api/end-session", {})
    sources[METADATA + "/revision/main?blobs=true"] = dict(HF, sha="e" * 40)
    again = demo_user(base, "alex")
    assert again.request(LIST + "/" + item["id"] + "/open", {})[0] == 200
    assert again.request("/api/models") == (200, [pinned])
    assert pinned["manifest"]["revision"] == SHA
    assert pinned["manifest"]["checkpoint"] == "policies/arm.npz"
    updated = again.request("/api/model-links", {"update": pinned["id"]})[1]["model"]
    assert updated["manifest"]["revision"] == "e" * 40


def test_saved_upload_is_private_and_disappears_only_after_the_last_chat(account_site, tmp_path):
    from test_account_decisions import account, decision, pending

    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    original = demo_user(base)
    model = upload(original, name="Maya-private.npz")[1]
    first, = original.request(LIST)[1]
    second = demo_user(base)
    uploads = LIST + "/uploads"
    choose = {"id": model["id"]}
    assert admin.request(uploads) == (200, [])
    assert admin.request(uploads, choose)[0] == 404
    assert second.request(uploads) == (200, [model])
    assert second.request(uploads, choose) == (200, model)
    saved, previous = second.request(LIST)[1]
    assert previous == first and saved["title"] == model["name"]
    assert second.request(LIST + "/" + first["id"] + "/delete",
                          {"revision": first["revision"], "confirm": True})[0] == 200
    assert second.request(uploads) == (200, [model])
    assert second.request("/api/campaign", campaign(model))[0] == 200
    last, = second.request(LIST)[1]
    third = demo_user(base)
    assert third.request(LIST + "/" + last["id"] + "/delete",
                         {"revision": last["revision"], "confirm": True})[0] == 200
    # Neither uploading client has made another request since deletion.
    assert not list(tmp_path.rglob("*.npz"))
    for owner in (original, second, third):
        assert owner.request(uploads) == (200, [])
        assert owner.request("/api/models") == (200, [])
        assert owner.request("/api/new-run", {})[0] == 200
        assert owner.request(uploads, choose)[0] == 404
        assert owner.request("/api/campaign", campaign(model))[0] == 404
        assert owner.request(LIST) == (200, [])


def test_browser_reopens_a_saved_upload_and_reuses_it_in_a_new_chat(browser_workspace, account_site, tmp_path):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True)
    owner = first_admin(base, tmp_path)
    model = upload(owner)[1]
    owner.request("/api/end-session", {})
    page = browser_workspace(base, "alex")
    entry = page.get_by_role("button", name="Reach.npz", exact=True)
    entry.click()
    expect(page.locator("#model")).to_have_value(model["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    page.get_by_role("button", name="New chat").click()
    expect(page.locator("#model")).to_be_disabled()
    page.locator("#model-options summary").click()
    picker = page.get_by_label("Saved uploads")
    expect(picker).to_contain_text("Reach.npz")
    picker.select_option(model["id"])
    page.get_by_role("button", name="Use upload").click()
    expect(page.locator("#model")).to_have_value(model["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(entry).to_have_count(2)


STORAGE = LIST + "/storage"


def test_both_storage_warnings_start_at_exactly_eighty_percent(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True), tmp_path)
    assert upload(owner)[0] == 201
    row, = owner.request(LIST)[1]
    used = owner.request(STORAGE)[1]["used"]
    # Align to four bytes so 80% of an integral byte limit is exact.
    if used % 4:
        rename = LIST + "/" + row["id"] + "/rename"
        title = row["title"] + "A" * (4 - used % 4)
        assert owner.request(rename, {"title": title, "revision": row["revision"]})[0] == 200
        used = owner.request(STORAGE)[1]["used"]
    assert used % 4 == 0
    boundary = used * 5 // 4
    for limit, expected in [(boundary + 1, False), (boundary, True), (boundary - 1, True)]:
        base = account_site(offline_demo=True, account_limit_bytes=limit, installation_limit_bytes=limit)
        status, storage = demo_user(base, "alex").request(STORAGE)
        assert status == 200 and storage["used"] == used
        assert storage["warning"] is expected
        assert storage["installation_warning"] is expected


def test_usage_counts_a_shared_file_once_and_shows_admin_only_the_total(account_site, tmp_path):
    from test_account_decisions import account, decision, pending

    base = account_site(offline_demo=True)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    status, empty = owner.request(STORAGE)
    assert status == 200
    assert empty == {"used": 0, "limit": 2_147_483_648, "warning": False, "installation_warning": False}
    model = upload(owner, name="Owners-only.npz")[1]
    before = owner.request(STORAGE)[1]["used"]
    assert 11_494 < before < 12_494
    second = demo_user(base)
    assert second.request(LIST + "/uploads", {"id": model["id"]})[0] == 200
    after = owner.request(STORAGE)[1]["used"]
    assert before < after < 13_494
    assert admin.request(STORAGE) == (200, dict(empty, installation={"used": after, "limit": 21_474_836_480}))
    for row in owner.request(LIST)[1]:
        assert owner.request(LIST + "/" + row["id"] + "/delete",
                             {"confirm": True, "revision": row["revision"]})[0] == 200
    assert owner.request(STORAGE) == (200, empty)


def test_full_account_keeps_existing_history_readable_and_reclaims_space_on_delete(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True, account_limit_bytes=14_000), tmp_path)
    assert owner.request(STORAGE)[1]["warning"] is False
    status, first = upload(owner)
    assert status == 201
    stored = owner.request(STORAGE)[1]
    assert stored["limit"] == 14_000 and stored["warning"] is True
    item, = owner.request(LIST)[1]
    status, problem = upload(owner, name="Another.npz")
    assert status == 507
    assert "account" in problem["error"].lower() and "delete" in problem["error"].lower()
    assert owner.request(STORAGE)[1] == stored
    assert owner.request("/api/models") == (200, [first])
    assert owner.request(LIST + "/uploads") == (200, [first])
    path = LIST + "/" + item["id"]
    assert owner.request(path)[1]["draft"]["models"] == [first["id"]]
    assert owner.request(path + "/delete", {"confirm": True, "revision": item["revision"]})[0] == 200
    assert owner.request(STORAGE)[1]["used"] == 0
    assert upload(owner, name="Another.npz")[0] == 201


def test_installation_limit_rejects_another_account_without_exposing_the_first(account_site, tmp_path):
    from test_account_decisions import account, decision, pending

    base = account_site(offline_demo=True, account_limit_bytes=50_000, installation_limit_bytes=14_000)
    admin = first_admin(base, tmp_path)
    pending(base)
    assert admin.request("/api/admin/accounts", decision(account(admin)))[0] == 200
    owner = demo_user(base)
    assert upload(owner, name="Private.npz")[0] == 201
    assert owner.request(STORAGE)[1]["installation_warning"] is True
    status, problem = upload(admin)
    assert status == 507
    assert "installation" in problem["error"].lower() and "delete" in problem["error"].lower()
    assert "Private.npz" not in str(problem) and admin.request(LIST) == (200, [])
    assert admin.request(STORAGE)[1]["used"] == 0
    assert owner.request(LIST)[1][0]["title"] == "Private.npz"


def test_browser_warns_at_eighty_percent_and_clears_warning_after_deletion(browser_workspace, account_site, tmp_path):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True, account_limit_bytes=14_000)
    first_admin(base, tmp_path)
    page = browser_workspace(base, "alex")
    sidebar = page.get_by_role("complementary", name="Conversations")
    storage = sidebar.locator("#history-storage")
    expect(storage).to_contain_text("0%")
    expect(storage).not_to_contain_text("Delete")
    page.locator("#upload-model").set_input_files(POLICY)
    expect(storage).to_contain_text("Delete")
    expect(storage).to_contain_text("Installation")
    sidebar.get_by_role("button", name="Delete", exact=True).click()
    page.get_by_role("button", name="Delete conversation", exact=True).click()
    expect(storage).to_contain_text("0%")
    expect(storage).not_to_contain_text("Delete")


def test_title_growth_is_measured_in_bytes_and_rejected_without_a_revision_change(account_site, tmp_path):
    owner = first_admin(account_site(offline_demo=True, account_limit_bytes=11_900), tmp_path)
    assert upload(owner)[0] == 201
    item, = owner.request(LIST)[1]
    rename = LIST + "/" + item["id"] + "/rename"
    assert owner.request(rename, {"title": "🦾" * 100, "revision": item["revision"]})[0] == 507
    assert owner.request(LIST) == (200, [item])
    assert owner.request(rename, {"title": "Arm", "revision": item["revision"]})[0] == 200


def test_rejected_chat_and_setup_leave_no_edits_in_the_active_tab(account_site, tmp_path, agent):
    owner = first_admin(account_site(offline_demo=True, account_limit_bytes=11_800,
                                     llm_config=agent.config), tmp_path)
    model = upload(owner)[1]
    item, = owner.request(LIST)[1]
    conversation = {"conversation": item["id"]}
    initial = owner.request(STORAGE)[1]["used"]
    assert owner.request("/api/campaign", campaign(model))[0] == 507
    assert owner.request(CHAT, dict(conversation, cancel=True))[1]["draft"] == {"models": [model["id"]]}
    agent.answer = {"simulator": "mujoco"}
    assert owner.request(CHAT, dict(conversation, message="Recheck MuJoCo. " * 20))[0] == 507
    assert owner.request(CHAT, dict(conversation, cancel=True))[1]["draft"] == {"models": [model["id"]]}
    assert owner.request(CHAT, dict(conversation, message="Explain."))[0] == 507
    assert "Recheck MuJoCo" not in str(agent.received[-1])
    assert owner.request(LIST + "/" + item["id"])[1]["messages"] == []
    assert owner.request(STORAGE)[1]["used"] == initial
    assert owner.request(LIST) == (200, [item])


def test_concurrent_approvals_compete_for_one_reservation_across_listeners(account_site, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from test_account_sessions import StalledWorker, proposal

    worker = StalledWorker()
    limits = dict(offline_demo=True, demo_worker=worker, account_limit_bytes=20 * 1024**2)
    first = first_admin(account_site(**limits), tmp_path)
    second = demo_user(account_site(**limits), "alex")
    drafts = [(owner, proposal(owner)) for owner in (first, second)]
    previous = first.request(STORAGE)[1]["used"]
    gate = Barrier(2)

    def approve(pair):
        gate.wait(5)
        return pair[0].request("/api/approve", pair[1])

    try:
        with ThreadPoolExecutor() as pool:
            replies = list(pool.map(approve, drafts))
        assert sorted(status for status, _ in replies) == [202, 507]
        assert worker.started.wait(2)
        blocked = next(info for status, info in replies if status == 507)
        assert "account" in blocked["error"].lower() and "delete" in blocked["error"].lower()
        for owner in (first, second):
            usage = owner.request(STORAGE)[1]
            assert usage["warning"] is True
            assert usage["used"] == previous + 17_825_792
        active = next(owner for (owner, _), (status, _) in zip(drafts, replies) if status == 202)
        assert active.request("/api/end-session", {})[0] == 200
        remaining = second if active is first else first
        assert remaining.request(STORAGE)[1]["used"] == previous
        assert remaining.request(STORAGE)[1]["warning"] is False
    finally:
        worker.release.set()


def test_pool_reserves_only_runnable_combinations_before_dispatch(account_site, tmp_path):
    from test_machine_pool import check_in
    from test_pool_workspace import approval
    from testbed.worker_client import WorkerClient

    base = account_site(offline_demo=True, installation_limit_bytes=20 * 1024**2)
    owner = first_admin(base, tmp_path)
    identity = enroll(base, owner, "Private bench")
    check_in(base, identity, simulators=["mujoco"])
    client = WorkerClient(base, identity["token"])
    model = upload(owner)[1]
    both = dict(campaign(model), environments=["default", "long-arm"])
    status, proposal = owner.request("/api/campaign", both)
    assert status == 200 and not proposal["partial"]
    usage = owner.request(STORAGE)[1]
    status, problem = owner.request("/api/approve", approval(proposal))
    assert status == 507 and "installation" in problem["error"].lower()
    assert client.post("/api/worker/claim", {"cached": []}) == {}
    assert owner.request(STORAGE)[1] == usage
    partial = dict(campaign(model), environments=["default", "three-joint-arm"])
    status, proposal = owner.request("/api/campaign", partial)
    assert status == 200 and proposal["partial"]
    usage = owner.request(STORAGE)[1]
    assert owner.request("/api/approve", dict(approval(proposal), partial=True))[0] == 202
    active = owner.request(STORAGE)[1]
    assert active["installation_warning"] and active["used"] == usage["used"] + 17_825_792
    assert owner.request("/api/runs/" + proposal["id"] + "/cancel", {})[0] == 202
    assert owner.request(STORAGE)[1] == usage


def test_updating_a_linked_revision_keeps_the_other_model_and_task_pairings(account_site, tmp_path):
    from test_account_model_links import HF, LINK, METADATA
    from test_pool_workspace import approval

    sources = {METADATA + "?blobs=true": HF}
    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    owner = first_admin(base, tmp_path)
    private = upload(owner)[1]
    linked = owner.request("/api/model-links", {"link": LINK})[1]["model"]
    setup = dict(campaign(private), models=[private["id"], linked["id"]],
                 pairings=[{"model": private["id"], "task": "default"},
                           {"model": linked["id"], "task": "default"}])
    status, review = owner.request("/api/campaign", setup)
    assert status == 200
    sources[METADATA + "?blobs=true"] = dict(HF, sha="e" * 40)
    revised = owner.request("/api/model-links", {"update": linked["id"]})[1]["model"]
    assert owner.request("/api/approve", approval(review))[0] == 409
    item, = owner.request(LIST)[1]
    returning = demo_user(base, "alex")
    reopened = returning.request(LIST + "/" + item["id"] + "/open", {})[1]
    assert reopened["models"] == [private, revised]
    assert reopened["draft"]["pairings"] == [{"model": private["id"], "task": "default"},
                                             {"model": revised["id"], "task": "default"}]
    assert returning.request("/api/campaign", reopened["draft"])[0] == 200

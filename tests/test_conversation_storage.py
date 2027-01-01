"""Saved model inputs and bounded history through authenticated Workspace and worker HTTP."""
from test_account_access import account_site, demo_user  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_account_decisions import first_admin
from test_conversation_history import LIST, campaign
from test_machine_pool import enroll
from test_plugin_models import POLICY, SHA, upload
from test_pool_workspace import launch, wait_for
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

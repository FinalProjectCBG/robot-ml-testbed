"""Reopen saved Advanced setup selections in the signed-in Workspace."""
from test_account_access import account_site  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_account_decisions import first_admin
from test_account_model_links import HF, LINK, METADATA, sources  # noqa: F401
from test_conversation_history import campaign
from test_plugin_models import upload
from test_workspace_tasks import one_run


def test_an_upload_only_conversation_uses_fresh_defaults_after_a_multi_selection(
        account_site, tmp_path, browser_workspace):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True)
    owner = first_admin(base, tmp_path)
    first = upload(owner, name="First.npz")[1]
    setup = dict(campaign(first), environments=["long-arm", "default"], attacks=["sensor-noise", "sensor-offset"])
    assert owner.request("/api/campaign", setup)[0] == 200
    assert owner.request("/api/new-run", {})[0] == 200
    second = upload(owner, name="Second.npz")[1]
    page = browser_workspace(base, "alex")
    sidebar = page.locator("#chat-list")
    sidebar.get_by_role("button", name="First.npz").click()
    expect(page.locator("#model")).to_have_value(first["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#environment")).to_have_value("long-arm")
    expect(page.locator("#attack")).to_have_value("sensor-noise")
    expect(page.locator("#extra-environments input:checked")).to_have_count(1)
    expect(page.locator("#extra-attacks input:checked")).to_have_count(1)
    sidebar.get_by_role("button", name="Second.npz").click()
    expect(page.locator("#model")).to_have_value(second["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    with page.expect_request("**/api/propose") as request:
        page.locator("#review-test").click()
    assert request.value.post_data_json == campaign(second, "mock-sim")


def test_a_one_run_task_and_reference_stay_in_their_saved_conversation(account_site, tmp_path, browser_workspace):
    from playwright.sync_api import expect
    from test_workspace_references import POISONED
    from worker_fixture import LINK, REVISION, metadata

    reference = dict(name="Clean reach", for_sha256="777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813",
                     link=LINK + "/blob/" + REVISION + "/arm.npz", tolerance=0.2)
    base = account_site(offline_demo=True, model_metadata=metadata, pool_profiles={"references": [reference]})
    owner = first_admin(base, tmp_path)
    first = upload(owner, POISONED.read_bytes(), "First.npz")[1]
    setup = dict(campaign(first, "mock-sim"), one_run_task=one_run(), attacks=["poisoned-weights"],
                 references={first["id"]: "Clean reach"})
    del setup["tasks"]
    assert owner.request("/api/campaign", setup)[0] == 200
    assert owner.request("/api/new-run", {})[0] == 200
    second = upload(owner, name="Second.npz")[1]
    assert owner.request("/api/campaign", campaign(second, "mock-sim"))[0] == 200
    page = browser_workspace(base, "alex")
    sidebar = page.locator("#chat-list")
    sidebar.get_by_role("button", name="First.npz").click()
    expect(page.locator("#model")).to_have_value(first["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#reference")).to_have_value("Clean reach")
    fields = ["#one-run-instruction", "#joint-goal-1", "#joint-goal-2", "#joint-tolerance"]
    assert [page.locator(field).input_value() for field in fields] == ["touch the marked spot", "1", "-0.5", "0.5"]

    sidebar.get_by_role("button", name="Second.npz").click()
    expect(page.locator("#model")).to_have_value(second["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#reference")).to_be_hidden()
    expect(page.locator("#reference")).to_have_value("")
    page.locator("#one-run-task").check()
    expect(page.locator("#one-run-instruction")).to_be_visible()
    assert [page.locator(field).input_value() for field in fields] == ["", "", "", ""]
    expect(page.locator("#review-test")).to_be_disabled()


def test_update_revision_follows_the_primary_model_when_switching_saved_setups(
        account_site, tmp_path, browser_workspace, sources):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    owner = first_admin(base, tmp_path)
    private = upload(owner)[1]
    linked = owner.request("/api/model-links", {"link": LINK})[1]["model"]
    setup = dict(campaign(private, "mock-sim"), models=[linked["id"], private["id"]])
    assert owner.request("/api/campaign", setup)[0] == 200
    assert owner.request("/api/new-run", {})[0] == 200
    assert owner.request("/api/campaign", dict(setup, models=[private["id"], linked["id"]]))[0] == 200
    page = browser_workspace(base, "alex")
    sidebar = page.locator("#chat-list")
    sidebar.get_by_role("button", name="lab/reach").click()
    expect(page.locator("#model")).to_have_value(linked["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#update-model")).to_be_visible()
    sidebar.get_by_role("button", name="Reach.npz").click()
    expect(page.locator("#model")).to_have_value(private["id"])
    expect(page.locator("#review-test")).to_be_enabled()
    expect(page.locator("#update-model")).to_be_hidden()


def test_reopening_and_updating_a_revision_preserves_the_selected_tasks(
        account_site, tmp_path, browser_workspace, sources):
    from playwright.sync_api import expect

    base = account_site(offline_demo=True, model_metadata=sources.__getitem__)
    owner = first_admin(base, tmp_path)
    private = upload(owner)[1]
    linked = owner.request("/api/model-links", {"link": LINK})[1]["model"]
    setup = dict(campaign(private, "mock-sim"), models=[linked["id"], private["id"]], one_run_task=one_run(),
                 pairings=[{"model": private["id"], "task": "default"}, {"model": linked["id"], "task": "@one-run"}])
    assert owner.request("/api/campaign", setup)[0] == 200
    page = browser_workspace(base, "alex")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.locator("#chat-list").get_by_role("button", name="lab/reach").click()
    expect(page.locator("#model")).to_have_value(linked["id"])
    assert not errors
    assert page.locator("#run-note").inner_text() == ""
    expect(page.locator("#review-test")).to_be_enabled()
    pairings = page.locator("#pairings")
    expect(pairings.get_by_label("lab/reach · One-run task")).to_be_checked()
    expect(pairings.get_by_label("Reach.npz · Simulator task")).to_be_checked()
    expect(pairings.locator("input:checked")).to_have_count(2)

    sources[METADATA + "?blobs=true"] = dict(HF, sha="e" * 40)
    with page.expect_response("**/api/model-links") as updated:
        page.locator("#update-model").click()
    revised = updated.value.json()["model"]
    assert revised["id"] != linked["id"] and revised["manifest"]["revision"] == "e" * 40
    expect(page.locator("#model")).to_have_value(revised["id"])
    expect(page.locator("#attack")).to_be_enabled()
    expect(pairings.get_by_label("lab/reach · One-run task")).to_be_checked()
    expect(pairings.get_by_label("Reach.npz · Simulator task")).to_be_checked()
    expect(pairings.locator("input:checked")).to_have_count(2)
    expect(page.locator("#review-test")).to_be_enabled()
    with page.expect_response("**/api/propose") as reviewed:
        page.locator("#review-test").click()
    assert reviewed.value.status == 200
    assert reviewed.value.request.post_data_json["pairings"] == [
        {"model": revised["id"], "task": "@one-run"}, {"model": private["id"], "task": "default"}]
    first, second = reviewed.value.json()["pairs"]
    assert first["model"] == revised and first["task"]["label"] == "One-run task"
    assert second["model"] == private and second["task"] is None
    assert not errors

"""Reopen saved Advanced setup selections in the signed-in Workspace."""
from test_account_access import account_site  # noqa: F401
from test_account_chat import browser_workspace  # noqa: F401
from test_account_decisions import first_admin
from test_conversation_history import campaign
from test_plugin_models import upload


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

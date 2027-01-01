"""Confirmed model attachments at the signed-in Workspace composer in Chrome."""
from test_account_access import account_site  # noqa: F401
from test_account_chat import browser_workspace, lab  # noqa: F401
from test_plugin_models import POLICY, SHA
from test_workspace_chat import agent, isolated_home  # noqa: F401


def test_only_a_valid_upload_folds_the_picker_into_a_checked_attachment(lab, browser_workspace):
    from playwright.sync_api import expect

    page = browser_workspace(lab[0])
    selected = page.get_by_role("status", name="Selected models")
    upload = page.get_by_label("Upload model")
    page.locator("#model-options > summary").click()
    upload.set_input_files({"name": "broken.npz", "mimeType": "application/octet-stream", "buffer": b"broken"})
    expect(page.locator("#run-note")).to_contain_text("numeric NumPy")
    expect(selected).to_be_hidden()
    expect(page.get_by_label("Public link")).to_be_visible()
    expect(upload).to_be_visible()

    upload.set_input_files(POLICY)
    expect(selected.get_by_text("✓", exact=True)).to_be_visible()
    expect(selected).to_contain_text("bc_policy.npz")
    expect(selected).to_contain_text(SHA[:8])
    expect(page.get_by_label("Public link")).to_be_hidden()
    expect(upload).to_be_hidden()
    page.get_by_text("Attach model", exact=True).click()
    expect(upload).to_be_visible()
    expect(page.get_by_label("Public link")).to_be_visible()


def test_retrying_by_another_method_clears_the_previous_model_error(lab, browser_workspace):
    from playwright.sync_api import expect

    page = browser_workspace(lab[0])
    selected = page.get_by_role("status", name="Selected models")
    page.locator("#model-options > summary").click()
    page.get_by_label("Public link").fill("https://invalid.test/model")
    page.get_by_role("button", name="Check link").click()
    expect(page.locator("#model-feedback")).to_contain_text("public Hugging Face or GitHub")
    expect(selected).to_be_hidden()
    upload = page.get_by_label("Upload model")
    upload.set_input_files(POLICY)
    expect(page.locator("#chat-log")).to_contain_text("Which simulator")
    expect(selected).to_contain_text("bc_policy.npz")
    expect(page.locator("#model-answer")).to_be_hidden()

    page.get_by_text("Attach model", exact=True).click()
    upload.set_input_files({"name": "bad.npz", "mimeType": "application/octet-stream", "buffer": b"broken"})
    expect(page.locator("#run-note")).to_contain_text("numeric NumPy")
    expect(selected).to_contain_text("bc_policy.npz")
    page.get_by_label("Named model").select_option("Lab arm")
    expect(selected).to_contain_text("Lab arm")
    expect(page.locator("#run-note")).to_be_empty()


def test_attachments_follow_manual_comparisons_and_conversation_changes(lab, browser_workspace):
    from playwright.sync_api import expect

    page = browser_workspace(lab[0])
    page.set_viewport_size({"width": 390, "height": 844})
    selected = page.get_by_role("status", name="Selected models")
    ticks = selected.get_by_text("✓", exact=True)
    name = "joint-" + "a" * 80 + ".npz"
    page.get_by_label("Upload model").set_input_files(
        {"name": name, "mimeType": "application/octet-stream", "buffer": POLICY.read_bytes()})
    expect(page.locator("#chat-log")).to_contain_text("Which simulator")
    expect(selected).to_contain_text(name)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#advanced-setup > summary").click()
    page.get_by_text("Attach model", exact=True).click()
    page.get_by_label("Named model").select_option("Lab arm")
    expect(selected).to_contain_text("Lab arm")
    expect(selected).not_to_contain_text(name)
    page.locator("#add-models > summary").click()
    other = page.get_by_role("checkbox", name=name, exact=False)
    other.check()
    expect(ticks).to_have_count(2)
    expect(selected).to_contain_text(name)
    other.uncheck()
    expect(ticks).to_have_count(1)
    expect(selected).not_to_contain_text(name)
    page.get_by_role("button", name="New chat").click()
    expect(page.get_by_label("Upload model")).to_be_visible()
    expect(selected).to_be_hidden()
    page.locator("#chat-list button").first.click()
    expect(selected).to_contain_text("Lab arm")
    expect(ticks).to_have_count(1)

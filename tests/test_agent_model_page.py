"""The local model picker through the real page in Chrome."""
from testbed import secrets
from test_agent_model import DEMO, KEY, LOCAL, local_config, private, provider, website  # noqa: F401 (fixtures)
from test_page_in_chrome import chrome, opened, page, sync_api  # noqa: F401 (fixtures)


def test_choose_a_chat_model_in_the_browser_and_activate_it_on_new_run(private, provider, page):
    local_config(private, provider.url)
    secrets.set_secret("MY_KEY", KEY)
    with website(private) as base:
        opened(page, base)
        button = page.get_by_role("button", name="Agent model")
        sync_api.expect(button).to_be_visible(timeout=2000)
        button.press("Enter")
        dialog = page.get_by_role("dialog", name="Agent model")
        sync_api.expect(dialog).to_contain_text("manage_secrets.py set ANTHROPIC_API_KEY")
        assert dialog.get_by_role("button", name="Save for next run").is_disabled()
        choices = dialog.get_by_label("Configuration", exact=True)
        choices.select_option(DEMO)
        assert "scripted demo" in dialog.inner_text().lower() and "No key" in dialog.inner_text()
        choices.select_option(LOCAL)
        assert "MY_KEY" in dialog.inner_text() and KEY not in dialog.inner_text()
        assert provider.url in dialog.inner_text() and "may cost money" in dialog.inner_text()
        dialog.get_by_label("Model name").fill("other-model")
        dialog.get_by_label("Max tokens").fill("101")
        assert not provider.received
        dialog.get_by_role("button", name="Test connection").click()
        sync_api.expect(dialog).to_contain_text("Connection succeeded")
        assert len(provider.received) == 1 and provider.received[0][2]["model"] == "other-model"
        dialog.get_by_role("button", name="Save for next run").click()
        sync_api.expect(dialog).to_contain_text("Saved")
        assert "other-model" in dialog.inner_text() and "claude-opus" in dialog.inner_text()
        page.keyboard.press("Escape")
        assert "other-model" not in button.inner_text()
        page.get_by_role("button", name="New run", exact=True).click()
        sync_api.expect(button).to_contain_text("other-model")
        assert KEY not in page.inner_text("body") and "ANTHROPIC_API_KEY" not in page.inner_text("header")
        assert len(provider.received) == 1


def test_a_narrow_window_shows_why_the_startup_choice_is_locked(private, page):
    with website(private, llm_config="config/agent-llm.scripted-demo.json") as base:
        page.set_viewport_size({"width": 375, "height": 680})
        opened(page, base)
        page.get_by_role("button", name="Agent model").click()
        dialog = page.get_by_role("dialog", name="Agent model")
        sync_api.expect(dialog).to_contain_text("--llm-config")
        assert dialog.get_by_role("button", name="Save for next run").is_disabled()
        assert dialog.evaluate("(node) => node.scrollWidth <= node.clientWidth")
        page.get_by_role("button", name="Close").click()
        assert page.get_by_role("button", name="Agent model").evaluate("(node) => document.activeElement === node")


def test_missing_default_is_unavailable_and_demo_test_is_offline(private, page):
    local_config(private, "http://127.0.0.1:1/v1")
    with website(private) as base:
        opened(page, base)
        page.get_by_role("button", name="Agent model").click()
        dialog = page.get_by_role("dialog", name="Agent model")
        choice = dialog.get_by_label("Configuration", exact=True)
        choice.select_option(DEMO)
        assert "Unavailable" in dialog.inner_text() and "Anthropic · claude-opus-5-5" in dialog.inner_text()
        assert "Scripted demo · Local" in choice.inner_text() and "Private" in choice.inner_text()
        assert "agent-llm.scripted-demo.json" in dialog.inner_text()
        assert "offline" in dialog.inner_text().lower() and "may cost money" not in dialog.inner_text()
        dialog.get_by_role("button", name="Test connection").click()
        sync_api.expect(dialog).to_contain_text("Connection succeeded")

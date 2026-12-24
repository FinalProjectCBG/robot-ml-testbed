"""Ticket 71 on the page, in headless Google Chrome: a page left open on the old conversation can't act on the new one.

New run is pressed elsewhere (another tab, or a script) while the page stays open.
"""
from testbed.chat_ui import ChatApp
from test_chat_agent import ScriptedLLM, say
from test_chat_ui import http
from test_new_run import new_run
from test_page_in_chrome import asked, chrome, opened, page, served, sync_api  # noqa: F401  (chrome and page: fixtures)

RELOAD = "this page is on a conversation that has ended. Reload the page to go on in the new one."


def test_a_message_from_the_old_page_reaches_no_agent_the_page_says_to_reload_and_keeps_what_was_typed(page, tmp_path):
    app = ChatApp(ScriptedLLM(say("Which model?"), say("Hello from the new one.")), out_dir=tmp_path / "runs")
    typed = "  Test <b>my</b> policy,\nthen stop. "
    with served(app) as base:
        opened(page, base)
        asked(page, "Hello.")
        assert new_run(base, confirm=True)[0] == 200

        page.fill("#input", typed)
        page.press("#input", "Enter")

        page.get_by_text(f"Not sent: {RELOAD}", exact=True).wait_for(timeout=15000)
        assert page.input_value("#input") == typed
        assert "policy" not in page.inner_text("#messages")  # it isn't in the chat as if it had been said
        assert "Which model?" in page.inner_text("#messages")
        assert len(app.session.llm.calls) == 1
        assert http("GET", base + "/api/state")[1]["conversation"]["phase"] == "setup"
        page.reload()
        asked(page, "Hello.")
        assert "Hello from the new one." in page.inner_text("#messages")

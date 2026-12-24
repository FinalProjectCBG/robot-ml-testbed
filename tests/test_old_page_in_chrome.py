"""Ticket 71 on the page, in headless Google Chrome: a page left open on the old conversation can't act on the new one.

New run is pressed elsewhere (another tab, or a script) while the page stays open.
"""
import threading

from testbed.chat_ui import ChatApp
from testbed.run_interview import ModelRecords
from test_chat_agent import ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_chat_ui import http
from test_conversation_context import propose_command
from test_new_run import held_ssh, new_run
from test_page_in_chrome import (  # noqa: F401  (chrome and page: fixtures)
    asked, chrome, opened, page, run_of, served, sync_api, until)
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ANSWERS, interview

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
        assert page.input_value("#input") == typed  # what the user was told to do doesn't lose it
        asked(page, "Hello.")
        assert "Hello from the new one." in page.inner_text("#messages")


def with_a_report_and_its_files(page, base):
    """Run a test on lab-gpu, then open the page with the agent's report of it: the user approves in the page."""
    opened(page, base)
    asked(page, "Test my cluster model.")
    page.get_by_role("button", name="Approve and run").click()
    page.wait_for_selector("text=Explained.", timeout=90000)
    page.get_by_text("Files left on lab-gpu", exact=False).click()


def remote_app(tmp_path, *turns):
    run = remote_request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"],
                         metadata={"reasons": {"sensor-offset": "a check"}})
    return ChatApp(ScriptedLLM(call("propose_request", request=run), say("Approve to run."), say("Explained."), *turns),
                   out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"))


def test_a_fetch_from_the_old_page_reaches_neither_conversation_nor_agent_and_the_page_says_to_reload(
        remote, page, tmp_path):
    app = remote_app(tmp_path)
    with served(app) as base:
        with_a_report_and_its_files(page, base)
        calls = len(app.session.llm.calls)
        assert new_run(base, confirm=True)[0] == 200
        page.fill("#input", "What I am typing")

        page.get_by_role("button", name="Fetch", exact=True).first.click()

        page.get_by_text(f"Not fetched: {RELOAD}", exact=True).wait_for(timeout=15000)
        assert page.get_by_text("Command approval").count() == 0
        assert http("GET", base + "/api/state")[1]["commands"] == [] and len(app.session.llm.calls) == calls
        assert page.input_value("#input") == "What I am typing"


def test_the_cards_left_on_the_old_page_do_nothing_say_to_reload_and_keep_the_answers_typed(remote, page, tmp_path):
    records = tmp_path / "model-records.json"
    ModelRecords(records).save("arm-policy", {"answers": {k: v for k, v in ANSWERS.items() if k != "model_location"}})
    ran = tmp_path / "ran"
    app = ChatApp(ScriptedLLM(call("propose_request", request=local_request()), interview(),
                              propose_command(f'touch "{ran}"'), say("All yours.")),
                  out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="slurm"), model_records=records)
    with served(app) as base:
        opened(page, base)
        asked(page, "Test arm-policy.")
        page.locator(".interview input[type=text]").fill("/data/models/arm.npz")
        assert new_run(base, confirm=True)[0] == 200
        saved, before = records.read_bytes(), http("GET", base + "/api/state")[1]
        page.on("dialog", lambda dialog: dialog.accept())

        for name, says in (("Approve and run", "Not approved"), ("Use these", "Not saved"), ("Run once", "Not run"),
                           ("Reject", "Not rejected"), ("New run", "No new conversation")):
            page.get_by_role("button", name=name, exact=True).click()
            page.get_by_text(f"{says}: {RELOAD}", exact=True).wait_for(timeout=15000)

        assert page.locator(".interview input[type=text]").input_value() == "/data/models/arm.npz"
        assert http("GET", base + "/api/state")[1] == before
        assert records.read_bytes() == saved and not ran.exists() and len(app.session.llm.calls) == 4


def test_a_fetch_that_ends_on_the_old_page_does_not_put_the_new_conversations_status_beside_the_old_chat(
        remote, page, tmp_path):
    app = remote_app(tmp_path)
    with served(app) as base:
        with_a_report_and_its_files(page, base)
        page.get_by_role("button", name="Fetch", exact=True).first.click()
        started, go_on = held_ssh(remote, tmp_path)
        try:
            page.get_by_role("button", name="Run once").click()
            until(started.exists)
            assert new_run(base, confirm=True)[0] == 200
        finally:
            go_on.write_text("")

        page.wait_for_selector("text=Fetched once")  # it finishes, on the page that started it
        sync_api.expect(page.locator("#status-line")).to_have_text("T" + RELOAD[1:], timeout=15000)
        assert http("GET", base + "/api/state")[1]["commands"] == []

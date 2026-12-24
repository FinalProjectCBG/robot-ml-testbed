"""Ticket 70 on the page, in headless Google Chrome: the New run button, its question, and the page it leaves.

The page is driven with the scripted LLM and the fake remote machine of the other page tests.
"""
import threading
from pathlib import Path

import testbed.agent as agent
from testbed.chat_ui import ChatApp
from testbed.run_interview import ModelRecords
from test_chat_agent import ScriptedLLM, call, say
from test_chat_agent import request as local_request
from test_chat_ui import http
from test_conversation_context import propose_command
from test_new_run import held_ssh
from test_page_in_chrome import (  # noqa: F401  (chrome and page: fixtures)
    approved_in_page, asked, chrome, held, local_app, opened, page, run_of, second_scenario_runs, served, sync_api,
    until)
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ANSWERS, interview

# Keeps in `window.wentOn` whether the text given was in sight, in the part of the page given, each time the New run button went on.
WATCH_BUTTON = """([part, shown]) => {
  const button = document.querySelector("#new-run");
  window.wentOn = [];
  new MutationObserver(() => {
    if (!button.disabled) window.wentOn.push(document.querySelector(part).innerText.includes(shown));
  }).observe(button, { attributes: true, attributeFilter: ["disabled"] });
}"""


def button(page):
    return page.get_by_role("button", name="New run", exact=True)


def goes(page, state):
    """Wait until the New run button is "on" or "off"."""
    expected = sync_api.expect(button(page))
    (expected.to_be_enabled if state == "on" else expected.to_be_disabled)(timeout=15000)


def test_the_button_is_at_the_right_end_of_the_status_line(page, tmp_path):
    with served(ChatApp(ScriptedLLM(), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        line, box = page.locator("#status-line").bounding_box(), button(page).bounding_box()

    assert 1240 <= box["x"] + box["width"] <= 1280  # the page is 1280 wide
    assert box["y"] <= line["y"] and line["y"] + line["height"] <= box["y"] + box["height"]  # on the same line


def test_the_button_is_off_from_the_approval_until_the_explanation_is_shown_not_only_until_the_server_has_it(
        page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        opened(page, base)
        goes(page, "on")
        approved_in_page(page, base)
        assert button(page).is_disabled()  # at once: the run has only just been approved
        page.evaluate(WATCH_BUTTON, ["#messages", "Explained."])
        until(lambda: second_scenario_runs(tmp_path))

        release.write_text("")

        until(lambda: run_of(base)["state"] == "done")
        assert button(page).is_disabled()  # the server has the explanation; the page is still replaying the run
        page.wait_for_selector("text=Explained.", timeout=60000)
        goes(page, "on")
        assert page.evaluate("() => window.wentOn") == [True]


def test_after_a_failed_run_the_button_goes_on_once_its_failure_is_shown(page, tmp_path, monkeypatch):
    go_on = threading.Event()

    def broken(*args, **kwargs):
        assert go_on.wait(30), "the test never let the run fail"
        raise RuntimeError("the runtime stopped answering")

    monkeypatch.setattr(agent, "run_request", broken)
    app = ChatApp(ScriptedLLM(call("propose_request", request=local_request()), say("Approve to run.")),
                  out_dir=tmp_path / "runs")
    with served(app) as base:
        approved_in_page(page, base)
        page.evaluate(WATCH_BUTTON, ["#panel", "The run failed: the runtime stopped answering"])
        assert button(page).is_disabled()

        go_on.set()

        page.get_by_text("The run failed: the runtime stopped answering").wait_for(timeout=15000)
        goes(page, "on")
        assert page.evaluate("() => window.wentOn") == [True]


def test_after_a_failed_explanation_the_button_goes_on_once_the_page_says_that_it_failed(page, tmp_path):
    def unreachable(messages):
        raise RuntimeError("the LLM is unreachable")

    app, release = local_app(tmp_path)
    app.session.llm.script[-1:] = [unreachable]
    with served(app) as base:
        approved_in_page(page, base)
        page.evaluate(WATCH_BUTTON, ["#messages", "The agent could not explain the report"])
        until(lambda: second_scenario_runs(tmp_path))
        assert button(page).is_disabled()

        release.write_text("")

        page.get_by_text("The agent could not explain the report").wait_for(timeout=60000)
        goes(page, "on")
        assert page.evaluate("() => window.wentOn") == [True]


def test_after_a_reload_during_a_run_the_button_is_off_until_the_run_has_been_explained(page, tmp_path):
    app, release = local_app(tmp_path)
    with served(app) as base:
        approved_in_page(page, base)
        until(lambda: second_scenario_runs(tmp_path))
        page.reload()
        page.wait_for_selector("text=Phase: Running")

        assert button(page).is_disabled()
        release.write_text("")

        page.wait_for_selector("text=Phase: Debugging", timeout=60000)
        goes(page, "on")


def test_the_button_is_off_while_the_agent_answers_a_message(page, tmp_path):
    answer, release = held(say("Which model shall I test?"))
    with served(ChatApp(ScriptedLLM(answer), out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        goes(page, "on")
        page.fill("#input", "Hello.")
        page.press("#input", "Enter")
        page.wait_for_selector("text=The agent is thinking")

        thinking = button(page).is_disabled()
        release.set()

        page.wait_for_selector("text=Which model shall I test?")
        goes(page, "on")
        assert thinking


def test_the_button_is_off_while_an_approved_command_runs(remote, page, tmp_path):
    started, ends = tmp_path / "started", tmp_path / "ends"
    command = f'touch "{started}"; while [ ! -e "{ends}" ]; do sleep 0.05; done; echo done'
    app = ChatApp(ScriptedLLM(propose_command(command), say("Run it?"), say("It has ended.")),
                  out_dir=tmp_path / "runs", machines=registry(tmp_path))
    with served(app) as base:
        opened(page, base)
        asked(page, "Look at the machine.")
        goes(page, "on")  # a command that only waits doesn't keep it off
        page.get_by_role("button", name="Run once").click()
        try:
            until(started.exists)
            running = button(page).is_disabled()
        finally:
            ends.write_text("")

        page.wait_for_selector("text=It has ended.")
        goes(page, "on")
        assert running


def test_the_button_is_off_while_the_agent_writes_the_proposal_after_use_these(remote, page, tmp_path):
    records = tmp_path / "model-records.json"  # it has every answer: the form has nothing left to ask
    ModelRecords(records).save("arm-policy", {"answers": ANSWERS})
    answer, release = held(say("Here it is."))
    app = ChatApp(ScriptedLLM(interview(), say("Press Use these."), answer), out_dir=tmp_path / "runs",
                  machines=registry(tmp_path, scheduler="slurm"), model_records=records)
    with served(app) as base:
        opened(page, base)
        asked(page, "Run the testbed on arm-policy.")
        goes(page, "on")
        page.get_by_role("button", name="Use these").click()
        until(lambda: len(app.session.llm.calls) == 3)

        writing = button(page).is_disabled()
        release.set()

        page.wait_for_selector("text=Here it is.")
        goes(page, "on")
        assert writing


def ready_to_leave(tmp_path):
    """An app whose conversation has a report on the page, a suggested fix (P2) and a command (C1) that still wait."""
    propose = call("propose_request", request=local_request())
    return ChatApp(ScriptedLLM(propose, say("Approve to run."), propose, say("Explained."),
                               propose_command("nvidia-smi"), say("Run it?"), say("Hello again.")),
                   out_dir=tmp_path / "runs", machines=registry(tmp_path))


def with_the_report_and_what_waits(page, base):
    """Drive the page to the state `ready_to_leave` describes; returns the folder of the report."""
    approved_in_page(page, base)
    page.get_by_role("button", name="Show proposal P2").wait_for(timeout=60000)
    asked(page, "Look at the GPUs.")
    goes(page, "on")
    return http("GET", base + "/api/state")[1]["conversation"]["runs"][0]["folder"]


def answers_dialogs(page, accept):
    """Accept or cancel every question the page asks from now on; returns the texts of those asked."""
    texts = []

    def answer(dialog):
        texts.append(dialog.message)
        dialog.accept() if accept else dialog.dismiss()

    page.on("dialog", answer)
    return texts


def test_the_question_shows_the_report_folder_and_what_waits_and_cancelling_it_keeps_everything(
        remote, page, tmp_path):
    with served(ready_to_leave(tmp_path)) as base:
        folder = with_the_report_and_what_waits(page, base)
        before = page.inner_text("#messages"), page.inner_text("#panel"), page.inner_text("#status")
        assert "Command approval C1" in before[0] and "Full report (Markdown)" in before[1]
        texts = answers_dialogs(page, accept=False)

        button(page).focus()
        page.keyboard.press("Enter")

        until(lambda: page.wait_for_timeout(50) or texts)
        goes(page, "on")
        assert texts == [f"""Start a new conversation? This one is cleared and can't be reopened.

The last report is saved in:
{folder}

Proposal P2 is still waiting: it will never run.
Command C1 is still waiting: it will never run."""]
        assert (page.inner_text("#messages"), page.inner_text("#panel"), page.inner_text("#status")) == before
        page.get_by_role("button", name="Run once").wait_for()
        page.keyboard.press("Enter")  # the keyboard is still on New run
        until(lambda: page.wait_for_timeout(50) or len(texts) == 2)


def test_a_proposal_that_arrives_while_the_question_is_open_is_asked_about_before_anything_is_cleared(page, tmp_path):
    llm = ScriptedLLM(say("Hello."), call("propose_request", request=local_request()), say("Approve it."))
    texts = []
    with served(ChatApp(llm, out_dir=tmp_path / "runs")) as base:
        opened(page, base)
        asked(page, "Hello.")

        def answer(dialog):
            texts.append(dialog.message)
            if len(texts) == 1:  # it arrives in another tab, on the same conversation
                http("POST", base + "/api/message", {"text": "Test my policy."})
                dialog.accept()
            else:
                dialog.dismiss()

        page.on("dialog", answer)
        button(page).click()
        until(lambda: page.wait_for_timeout(50) or len(texts) == 2)
        goes(page, "on")

        assert "Proposal" not in texts[0] and "Proposal P1 is still waiting: it will never run." in texts[1]
        assert http("GET", base + "/api/state")[1]["proposal"]["id"] == "P1"
        assert "Hello." in page.inner_text("#messages")


EMPTY_CHAT = ("Type below which model to test and what could go wrong. The agent proposes a test request. "
              "Nothing runs until you approve it.")


def test_after_new_run_the_line_shows_setup_the_chat_is_empty_and_the_right_pane_is_closed_until_the_next_proposal(
        remote, page, tmp_path):
    app = ready_to_leave(tmp_path)
    app.session.llm.script[-1:] = [say("Hello again."), call("propose_request", request=local_request()), say("Approve it.")]
    with served(app) as base:
        with_the_report_and_what_waits(page, base)
        answers_dialogs(page, accept=True)

        button(page).click()

        sync_api.expect(page.locator("#status-line")).to_have_text("Phase: Setup", timeout=15000)
        assert page.inner_text("#messages").strip() == EMPTY_CHAT
        assert page.get_by_text(EMPTY_CHAT, exact=True).is_visible()
        assert not page.locator("#panel").is_visible() and page.locator("#panel").text_content() == ""
        page.keyboard.type("Hello.")  # the keyboard is in the message box
        page.keyboard.press("Enter")
        page.wait_for_selector("text=Hello again.")
        assert not page.locator("#panel").is_visible()
        asked(page, "Test my policy.")
        assert page.locator("#panel").is_visible()
        assert "Proposed test request" in page.inner_text("#panel") and "Report" not in page.inner_text("#panel")
        goes(page, "on")


def test_when_new_run_is_refused_the_chat_says_why_and_keeps_everything(page, tmp_path):
    answer, release = held(say("Hello from the other tab."))
    app = ChatApp(ScriptedLLM(say("Which model?"), answer), out_dir=tmp_path / "runs")
    with served(app) as base:
        opened(page, base)
        asked(page, "Hello.")
        other_tab = threading.Thread(target=http, args=("POST", base + "/api/message", {"text": "Hello too."}))
        other_tab.start()
        try:
            until(lambda: len(app.session.llm.calls) == 2)
            button(page).click()
            page.wait_for_selector("text=No new conversation: New run waits for the agent, which is answering")
        finally:
            release.set()
            other_tab.join(30)

        assert "Which model?" in page.inner_text("#messages")
        goes(page, "on")


def test_a_fetch_leaves_the_button_on_the_question_says_it_is_still_copying_and_it_ends_outside_the_new_conversation(
        remote, page, tmp_path):
    run = remote_request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"],
                         metadata={"reasons": {"sensor-offset": "a check"}})
    app = ChatApp(ScriptedLLM(call("propose_request", request=run), say("Approve to run."), say("Explained."),
                              propose_command("echo one"), say("Run one?"), propose_command("echo two"), say("Or two?")),
                  out_dir=tmp_path / "runs", machines=registry(tmp_path, scheduler="none"))
    with served(app) as base:
        _, turn = http("POST", base + "/api/message", {"text": "Test my cluster model."})
        http("POST", base + "/api/approve", {"proposal": turn["proposal"]["id"], "digest": turn["proposal"]["digest"]})
        until(lambda: run_of(base)["state"] in ("done", "error"))
        wanted = next(f for f in run_of(base)["report"]["remote_files"] if f["size"])
        folder = http("GET", base + "/api/state")[1]["conversation"]["runs"][0]["folder"]
        http("POST", base + "/api/runs/R1/fetch", {"path": wanted["path"]})
        started, go_on = held_ssh(remote, tmp_path)
        opened(page, base)
        texts = answers_dialogs(page, accept=True)
        try:
            page.get_by_role("button", name="Run once").click()
            until(started.exists)
            goes(page, "on")
            button(page).click()
            page.get_by_text(EMPTY_CHAT, exact=True).wait_for()
            asked(page, "Look at the machine.")  # a command of the new conversation waits when the Fetch ends
            chat = page.inner_text("#messages")
        finally:
            with page.expect_response(lambda r: r.url.endswith("/api/commands/run")) as answer:
                go_on.write_text("")

        assert texts == [f"""Start a new conversation? This one is cleared and can't be reopened.

The last report is saved in:
{folder}

Fetch C1 is still copying: it goes on, and saves its file in the folder of its run."""]
        saved = answer.value.json()["command"]["result"]["saved_to"]
        assert (Path(folder) / saved).read_bytes() == Path(wanted["path"]).read_bytes()
        page.wait_for_timeout(300)  # the page has had the Fetch's answer
        assert page.inner_text("#messages") == chat
        asked(page, "Something else.")
        assert page.get_by_text("Replaced by a newer command: it did not run.", exact=True).count() == 1
        assert page.get_by_role("button", name="Run once").count() == 1  # only the newest command can run

"""Ticket 71 at the chat UI's HTTP API: after New run, nothing left from the old conversation acts on the new one.

The scripted LLM and the fake remote machine are those of the other tests.
"""
import threading

import testbed.agent as agent
import testbed.chat_ui as chat_ui
from test_chat_agent import call, request, say
from test_chat_ui import http, wait_for_run
from test_confirm_a_fix import RETRAINED, TESTED, policy_at, proposing
from test_conversation_context import approve, conversation, message, propose_command
from test_new_run import new_run
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ANSWERS, interview, ui  # noqa: F401  (ui: a fixture: (base URL, the app))


def test_proposal_numbers_go_on_after_new_run_also_after_several_in_a_row(ui):
    propose = call("propose_request", request=request())
    base, _ = ui({}, propose, propose, say("Approve one."), propose, say("Approve it."), propose, say("Approve it."))
    assert message(base, "Test my policy, twice.")["proposal"]["id"] == "P2"

    assert new_run(base, confirm=True)[0] == 200
    after_one = message(base, "Test my policy.")["proposal"]["id"]
    for _ in range(3):  # the last two end an empty conversation
        assert new_run(base, confirm=True)[0] == 200
    after_four = message(base, "Test my policy.")["proposal"]["id"]

    assert (after_one, after_four) == ("P3", "P4")


def test_the_old_conversations_proposal_cannot_be_approved_with_its_own_id_and_digest(ui):
    """Not even by a script, which names no conversation; nor while the new one has the same request waiting."""
    turns = call("propose_request", request=request()), say("Approve it to run.")
    base, _ = ui({}, *turns, *turns)
    old = message(base, "Test my policy.")["proposal"]
    assert new_run(base, confirm=True)[0] == 200
    its_own = {"proposal": old["id"], "digest": old["digest"]}

    alone = http("POST", base + "/api/approve", its_own)
    new = message(base, "Test my policy.")["proposal"]
    beside_a_new_one = http("POST", base + "/api/approve", its_own)

    assert alone == (400, {"error": "there is no proposal to approve"})
    assert beside_a_new_one == (400, {"error": "a newer proposal replaced this one; approve the request shown now"})
    state = http("GET", base + "/api/state")[1]
    assert state["runs"] == [] and state["proposal"]["id"] == new["id"] == "P2"


def test_a_commands_approval_from_the_old_conversation_never_runs_an_identical_command_of_the_new_one(
        ui, remote, tmp_path):
    ran = tmp_path / "ran"
    turns = propose_command(f'touch "{ran}"'), say("Run it?")
    base, _ = ui(registry(tmp_path), *turns, *turns, *turns)
    [old] = message(base, "Look at the GPUs.")["commands"]
    assert new_run(base, confirm=True)[0] == 200
    [second] = message(base, "Look at the GPUs.")["commands"]
    for _ in range(2):
        assert new_run(base, confirm=True)[0] == 200
    [third] = message(base, "Look at the GPUs.")["commands"]
    assert old["digest"] == third["digest"]  # the same line on the same machine: the digest can't tell them apart

    status, answer = http("POST", base + "/api/commands/run", {"command": old["id"], "digest": old["digest"]})

    assert (status, answer) == (400, {"error": "no command 'C1'"})
    assert (old["id"], second["id"], third["id"]) == ("C1", "C2", "C3")
    [waiting] = http("GET", base + "/api/state")[1]["commands"]
    assert waiting["state"] == "waiting" and not ran.exists()


def test_a_form_of_the_old_conversation_cannot_be_answered_and_form_numbers_go_on(ui, remote, tmp_path):
    turns = interview(), say("Fill in the form.")
    base, app = ui(registry(tmp_path, scheduler="slurm"), *turns, *turns, *turns)
    old = message(base, "Run the testbed on arm-policy.")["form"]
    assert new_run(base, confirm=True)[0] == 200
    second = message(base, "Run the testbed on arm-policy.")["form"]
    for _ in range(2):
        assert new_run(base, confirm=True)[0] == 200
    third = message(base, "Run the testbed on arm-policy.")["form"]

    status, answer = http("POST", base + "/api/interview", {"form": old["id"], "answers": ANSWERS})

    assert (status, answer) == (400, {"error": "this is not the run interview form shown now"})
    assert (old["id"], second["id"], third["id"]) == ("F1", "F2", "F3")
    assert http("GET", base + "/api/state")[1]["form"] == third  # still there to be answered
    assert len(app.session.llm.calls) == 6 and not (tmp_path / "config" / "model-records.json").exists()


OLD_PAGE = "this page is on a conversation that has ended. Reload the page to go on in the new one."


def on(base):
    """The conversation a page opened now is on."""
    return http("GET", base + "/api/state")[1]["conversation_id"]


def test_a_message_from_a_page_on_the_old_conversation_is_refused_and_never_reaches_the_agent(ui):
    base, app = ui({}, say("Hello."), say("Hello again."))
    old = on(base)
    assert http("POST", base + "/api/message", {"text": "Hello.", "conversation_id": old})[0] == 200
    assert new_run(base, confirm=True)[0] == 200

    status, answer = http("POST", base + "/api/message", {"text": "Run it again.", "conversation_id": old})

    assert (status, answer) == (410, {"error": OLD_PAGE})
    assert len(app.session.llm.calls) == 1
    status, turn = http("POST", base + "/api/message", {"text": "Hello.", "conversation_id": on(base)})
    assert (status, turn["reply"]) == (200, "Hello again.")
    assert "Run it again." not in str(app.session.llm.calls[-1]["messages"])


# The testbed was stopped and started while a page stayed open: the numbers start again, so the page's P1, C1 and F1
# name the new conversation's too. `ui` called twice is that: two servers that share nothing but the files.

def test_after_a_restart_a_page_on_the_old_conversation_cannot_run_the_same_command_or_reject_it(ui, remote, tmp_path):
    ran = tmp_path / "ran"
    turns = propose_command(f'touch "{ran}"'), say("Run it?")
    machines = registry(tmp_path)
    before, _ = ui(machines, *turns)
    [card] = message(before, "Look at the GPUs.")["commands"]
    old = on(before)
    base, _ = ui(machines, *turns)
    [same] = message(base, "Look at the GPUs.")["commands"]
    assert (same["id"], same["digest"]) == (card["id"], card["digest"])
    body = {"command": card["id"], "digest": card["digest"], "conversation_id": old}

    ran_it = http("POST", base + "/api/commands/run", body)
    rejected = http("POST", base + "/api/commands/reject", body)

    assert ran_it == rejected == (410, {"error": OLD_PAGE})
    [waiting] = http("GET", base + "/api/state")[1]["commands"]
    assert waiting["state"] == "waiting" and not ran.exists()
    status, done = http("POST", base + "/api/commands/run", dict(body, conversation_id=on(base)))
    assert status == 200 and done["command"]["state"] == "ran" and ran.exists()


def test_after_a_restart_a_page_on_the_old_conversation_cannot_answer_the_form_with_the_same_number(
        ui, remote, tmp_path):
    turns = interview(), say("Fill in the form."), say("Thanks.")
    before, _ = ui(registry(tmp_path, scheduler="slurm"), *turns)
    form = message(before, "Run the testbed on arm-policy.")["form"]
    old = on(before)
    base, app = ui(registry(tmp_path, scheduler="slurm"), *turns)
    assert message(base, "Run the testbed on arm-policy.")["form"]["id"] == form["id"]
    body = {"form": form["id"], "answers": ANSWERS, "conversation_id": old}

    refused = http("POST", base + "/api/interview", body)

    assert refused == (410, {"error": OLD_PAGE})
    assert len(app.session.llm.calls) == 2 and not (tmp_path / "config" / "model-records.json").exists()
    assert http("POST", base + "/api/interview", dict(body, conversation_id=on(base)))[0] == 200


def test_a_page_on_the_old_conversation_cannot_approve_even_the_proposal_that_waits_now(ui):
    propose = call("propose_request", request=request()), say("Approve it to run.")
    base, _ = ui({}, *propose, *propose, say("Explained."))
    message(base, "Test my policy.")
    old = on(base)
    assert new_run(base, confirm=True)[0] == 200
    now = message(base, "Test my policy.")["proposal"]
    body = {"proposal": now["id"], "digest": now["digest"], "conversation_id": old}

    refused = http("POST", base + "/api/approve", body)

    assert refused == (410, {"error": OLD_PAGE})
    state = http("GET", base + "/api/state")[1]
    assert state["runs"] == [] and state["proposal"]["id"] == now["id"]
    status, answer = http("POST", base + "/api/approve", dict(body, conversation_id=on(base)))
    assert (status, answer) == (200, {"run": "R1"})
    wait_for_run(base, "R1")


def test_a_page_on_the_old_conversation_cannot_approve_a_changed_model_with_or_without_the_fix_confirmation(ui):
    base, _ = ui({}, say("Hello."), *proposing(policy_at(TESTED), policy_at(RETRAINED)))
    message(base, "Hello.")
    old = on(base)
    assert new_run(base, confirm=True)[0] == 200
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    fix = message(base, "I retrained it. Test it again.")["proposal"]
    assert fix["fix_of"]["run"] == "R1"
    body = {"proposal": fix["id"], "digest": fix["digest"], "conversation_id": old}

    refused = [http("POST", base + "/api/approve", dict(body, **said))
               for said in ({}, {"confirm_fix": False}, {"confirm_fix": True})]

    assert refused == [(410, {"error": OLD_PAGE})] * 3
    state = http("GET", base + "/api/state")[1]
    assert [run["id"] for run in state["runs"]] == ["R1"] and state["proposal"]["id"] == fix["id"]
    # On the new conversation, the confirmation still decides:
    here = dict(body, conversation_id=on(base))
    assert http("POST", base + "/api/approve", here)[0] == 400
    assert http("POST", base + "/api/approve", dict(here, confirm_fix=True)) == (200, {"run": "R2"})
    wait_for_run(base, "R2")


def a_file_left_by_a_run(ui, remote, tmp_path):
    """A conversation whose run R1 has ended and left files on lab-gpu; returns (its base URL, one file's path)."""
    run = remote_request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"],
                         metadata={"reasons": {"sensor-offset": "a check"}})
    base, _ = ui(registry(tmp_path, scheduler="none"), call("propose_request", request=run),
                 say("Approve it to run."), say("Explained."))
    run_id = approve(base, message(base, "Test my cluster model.")["proposal"])
    files = wait_for_run(base, run_id, timeout=90)["report"]["remote_files"]
    return base, files[0]["path"]


def test_a_fetch_from_a_page_on_the_old_conversation_is_refused(ui, remote, tmp_path):
    base, path = a_file_left_by_a_run(ui, remote, tmp_path)
    old = on(base)
    status, answer = http("POST", base + "/api/runs/R1/fetch", {"path": path, "conversation_id": old})
    assert status == 200 and answer["command"]["fetch"]["path"] == path  # until New run, it can
    assert new_run(base, confirm=True)[0] == 200

    refused = http("POST", base + "/api/runs/R1/fetch", {"path": path, "conversation_id": old})

    assert refused == (410, {"error": OLD_PAGE})
    assert http("GET", base + "/api/state")[1]["commands"] == []


def test_new_run_cannot_come_in_the_middle_of_a_fetch_and_put_its_card_in_the_new_conversation(
        ui, remote, tmp_path, monkeypatch):
    base, path = a_file_left_by_a_run(ui, remote, tmp_path)
    old, answers, unprintable = on(base), [], chat_ui._unprintable
    clicked = threading.Thread(target=lambda: answers.append(new_run(base, confirm=True)))

    def new_run_meanwhile(char):  # Fetch calls it while it makes the card's text: New run is pressed right then
        if clicked.ident is None:
            clicked.start()
            clicked.join(1)  # it ends now if nothing holds it back
        return unprintable(char)

    monkeypatch.setattr(chat_ui, "_unprintable", new_run_meanwhile)

    status, _ = http("POST", base + "/api/runs/R1/fetch", {"path": path, "conversation_id": old})

    clicked.join(30)
    assert status == 200 and [status for status, _ in answers] == [200]
    assert conversation(base)["runs"] == [] and http("GET", base + "/api/state")[1]["commands"] == []


def test_new_run_from_a_page_on_the_old_conversation_neither_asks_nor_clears_the_new_one(ui):
    base, _ = ui({}, say("Hello."), call("propose_request", request=request()), say("Approve it to run."))
    message(base, "Hello.")
    old = on(base)
    assert new_run(base, conversation_id=old, confirm=True)[0] == 200
    message(base, "Test my policy.")
    before = http("GET", base + "/api/state")[1]

    refused = [new_run(base, conversation_id=old), new_run(base, conversation_id=old, confirm=True)]

    assert refused == [(410, {"error": OLD_PAGE})] * 2
    assert http("GET", base + "/api/state")[1] == before


def test_after_a_restart_a_page_on_the_old_conversation_cannot_cancel_the_run_with_the_same_number(ui, monkeypatch):
    go_on, cancelled = threading.Event(), []

    def run_request(*args, cancel=None, **kwargs):
        assert go_on.wait(30)
        cancelled.append(cancel.is_set())
        raise RuntimeError("the test needs no report")

    monkeypatch.setattr(agent, "run_request", run_request)
    before, _ = ui({})
    old = on(before)
    base, _ = ui({}, call("propose_request", request=request()), say("Approve it to run."))
    run_id = approve(base, message(base, "Test my policy.")["proposal"])
    try:
        refused = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True, "conversation_id": old})
    finally:
        go_on.set()
    wait_for_run(base, run_id)

    assert refused == (410, {"error": OLD_PAGE}) and cancelled == [False]


def test_a_page_that_names_no_conversation_is_refused_and_a_script_acts_on_the_one_there_is_now(ui):
    base, app = ui({}, say("Hello."))
    page = {"Origin": base}  # a browser adds it to every request a page posts; a script sends none

    refused = [http("POST", base + "/api/message", dict(said, text="Hello."), headers=page)
               for said in ({}, {"conversation_id": None})]  # a page from before this check, or one that read no state

    assert refused == [(410, {"error": OLD_PAGE})] * 2 and not app.session.llm.calls
    status, turn = http("POST", base + "/api/message", {"text": "Hello."})
    assert (status, turn["reply"]) == (200, "Hello.")


def test_the_state_never_mixes_two_conversations_so_a_page_is_on_the_one_it_shows(ui, monkeypatch):
    base, _ = ui({}, call("propose_request", request=request()), say("Approve it to run."), say("Explained."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))
    before, answers, status_of = http("GET", base + "/api/state")[1], [], chat_ui.secret_store.status
    clicked = threading.Thread(target=lambda: answers.append(new_run(base, confirm=True)))

    def new_run_meanwhile(names):  # the state reads it while it is put together: New run is pressed right then
        if clicked.ident is None:
            clicked.start()
            clicked.join(1)  # it ends now if nothing holds it back
        return status_of(names)

    monkeypatch.setattr(chat_ui.secret_store, "status", new_run_meanwhile)

    state = http("GET", base + "/api/state")[1]

    clicked.join(30)
    after = http("GET", base + "/api/state")[1]
    assert [status for status, _ in answers] == [200] and before["conversation_id"] != after["conversation_id"]
    assert state in (before, after)

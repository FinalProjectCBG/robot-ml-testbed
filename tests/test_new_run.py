"""Ticket 70: New run starts a new conversation without restarting the testbed.

At the chat UI's HTTP API, with the scripted LLM and the fake remote machine of the other tests. The page's part is in
tests/test_new_run_in_chrome.py.
"""
import json
import threading
import time
from pathlib import Path

import pytest

import testbed
import testbed.agent as agent
from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, request, say
from test_chat_ui import http, wait_for_run
from test_conversation_context import approve, conversation, message, propose_command
from test_one_model_one_machine import STILL, on_lab_gpu, refusal, run_from_an_interview, vla
from test_remote_runs import private_secrets, registry, remote, remote_model  # noqa: F401  (two fixtures)
from test_remote_runs import request as remote_request
from test_run_interview import ANSWERS, interview, ui  # noqa: F401  (ui: a fixture: (base URL, the app))
from test_suggested_fixes import process_request, program

NOTHING_WAITS = {"proposal": None, "command": None}


def held(step):
    """A step of the scripted LLM that waits until the test sets the event returned with it."""
    release = threading.Event()

    def answer(messages):
        assert release.wait(30), "the test never released the agent"
        return step

    return answer, release


def until(check, timeout=30):
    deadline = time.time() + timeout
    while not check():
        assert time.time() < deadline, "timed out"
        time.sleep(0.02)


def refused(base):
    """Why New run is refused now, even when confirmed. Nothing is cleared by it."""
    before = http("GET", base + "/api/state")[1]
    status, answer = new_run(base, confirm=True)
    assert status == 400, answer
    after = http("GET", base + "/api/state")[1]
    assert after["conversation"]["runs"] == before["conversation"]["runs"] and after["commands"] == before["commands"]
    return answer["error"]


def new_run(base, **body):
    """Press New run. With `confirm`, as the page does it: ask first, then confirm what the question named."""
    if body.get("confirm") is True and "asked" not in body:
        asked = http("POST", base + "/api/new-run", {key: value for key, value in body.items() if key != "confirm"})
        if asked[0] == 200:  # it was empty, so nothing had to be confirmed
            return asked
        body = dict(body, asked=asked[1].get("asked"))
    return http("POST", base + "/api/new-run", body)


def test_without_confirmation_nothing_is_cleared_and_the_answer_has_the_last_reports_folder_and_what_still_waits(
        ui, remote, tmp_path):
    base, app = ui(registry(tmp_path), call("propose_request", request=request()), say("Approve it to run."),
                   say("Explained."), call("propose_request", request=request()), propose_command("nvidia-smi"),
                   say("Approve one."), say("Still here."))
    first = message(base, "Test my policy.")["proposal"]
    wait_for_run(base, approve(base, first))
    second = message(base, "Again, and look at the GPUs.")
    before = http("GET", base + "/api/state")[1]

    status, answer = new_run(base)

    assert status == 409 and "confirm" in answer["error"]
    assert answer["question"] == {"report_folder": str(tmp_path / "runs" / f"R1-{first['digest'][:8]}"),
                                  "waiting": {"proposal": second["proposal"]["id"],
                                              "command": second["commands"][0]["id"]},
                                  "copying": []}
    assert http("GET", base + "/api/state")[1] == before
    message(base, "Are you there?")
    assert "Test my policy." in str(app.session.llm.calls[-1]["messages"])


def test_after_confirmation_the_agent_has_none_of_the_earlier_messages_and_the_new_conversation_is_in_setup(
        ui, remote, tmp_path):
    base, app = ui(registry(tmp_path), propose_command("nvidia-smi"), say("Run it?"),
                   call("propose_request", request=request()), interview(), propose_command("uptime"),
                   say("Approve one."), say("Hello."))
    rejected = message(base, "Look at the GPUs.")["commands"][0]
    http("POST", base + "/api/commands/reject", {"command": rejected["id"]})  # the agent would hear so next
    message(base, "Test my policy.")

    status, answer = new_run(base, confirm=True)

    assert status == 200, answer
    state = http("GET", base + "/api/state")[1]
    assert state["conversation"] == {"phase": "setup", "machine": None, "model": None, "runs": []}
    assert (state["proposal"], state["form"], state["commands"], state["runs"]) == (None, None, [], [])
    message(base, "Hello.")
    [only] = app.session.llm.calls[-1]["messages"]
    assert only == {"role": "user", "content": "[From the testbed, not the user: where this conversation is now. "
                                               "Phase: setup.]\nHello."}


def test_machines_with_their_last_survey_allowed_folders_and_model_records_are_the_same_after_new_run(
        ui, remote, tmp_path):
    outputs = tmp_path / "out"
    run = remote_request(remote_model(outputs), scenarios=["sensor-offset"],
                         metadata={"reasons": {"sensor-offset": "a check"}})
    base, app = ui(registry(tmp_path, scheduler="none"), call("propose_request", request=run),
                   say("Approve it to run."), say("Explained."), interview(), say("Fill in the form."), say("Thanks."),
                   call("list_remote_folder", machine="lab-gpu", path=str(outputs)), say("Listed."))
    http("POST", base + "/api/machines/lab-gpu/survey", {})
    wait_for_run(base, approve(base, message(base, "Test my cluster model.")["proposal"]), timeout=90)
    form = message(base, "Now arm-policy.")["form"]
    http("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS})
    records = tmp_path / "config" / "model-records.json"
    machines, saved = http("GET", base + "/api/machines")[1], records.read_bytes()
    assert machines["machines"][0]["survey"] and str(outputs) in machines["machines"][0]["folders"]
    assert b"arm-policy" in saved

    assert new_run(base, confirm=True)[0] == 200

    assert http("GET", base + "/api/machines")[1] == machines
    assert records.read_bytes() == saved
    [tool] = message(base, "What did that run leave?")["tools"]
    assert not tool["is_error"], tool["result"]  # the agent may still look in the folder that the approval allowed


def test_new_run_is_refused_while_a_run_is_going_and_while_it_is_explained_and_works_after_the_explanation(
        ui, monkeypatch):
    go_on = threading.Event()

    def run_request(*args, **kwargs):
        assert go_on.wait(30)
        return testbed.run_request(*args, **kwargs)

    monkeypatch.setattr(agent, "run_request", run_request)
    explained, explain = held(say("Explained."))
    base, _ = ui({}, call("propose_request", request=request()), say("Approve it to run."), explained)
    run_id = approve(base, message(base, "Test my policy.")["proposal"])

    try:
        going = refused(base)
        go_on.set()
        until(lambda: conversation(base)["runs"][0]["state"] == "explaining")
        explaining = refused(base)
    finally:
        go_on.set()
        explain.set()
    wait_for_run(base, run_id)

    assert going == "New run waits for run R1, which is going"
    assert explaining == "New run waits for run R1, which is being explained"
    assert new_run(base, confirm=True)[0] == 200
    assert conversation(base)["runs"] == []


def fails(messages):
    raise ConnectionError("network down")


def test_new_run_works_after_a_failed_run_and_the_question_keeps_the_last_folder_that_has_a_report(
        ui, tmp_path, monkeypatch):
    base, _ = ui({}, call("propose_request", request=request()), say("Approve it to run."), fails,
                 call("propose_request", request=request()), say("Approve it to run."))
    first = message(base, "Test my policy.")["proposal"]
    explained = wait_for_run(base, approve(base, first))
    after_explanation = new_run(base)

    def run_request(*args, **kwargs):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(agent, "run_request", run_request)
    failed = wait_for_run(base, approve(base, message(base, "Again.")["proposal"]))
    after_failure = new_run(base)

    assert "could not explain" in explained["explanation"] and failed["state"] == "error"
    folder = str(tmp_path / "runs" / f"R1-{first['digest'][:8]}")
    for status, answer in (after_explanation, after_failure):  # it asks: neither failure keeps it off
        assert status == 409 and answer["question"]["report_folder"] == folder
    assert new_run(base, confirm=True)[0] == 200


def test_the_question_names_no_folder_when_no_run_has_a_report(ui, monkeypatch):
    def run_request(*args, **kwargs):
        raise RuntimeError("the disk is full")

    monkeypatch.setattr(agent, "run_request", run_request)
    base, _ = ui({}, call("propose_request", request=request()), say("Approve it to run."))
    wait_for_run(base, approve(base, message(base, "Test my policy.")["proposal"]))

    assert new_run(base)[1]["question"]["report_folder"] is None


def test_the_earlier_runs_report_files_are_unchanged_and_the_next_run_takes_the_next_number(ui, tmp_path):
    turns = call("propose_request", request=request()), say("Approve it to run."), say("Explained.")
    base, _ = ui({}, *turns, *turns)
    first = message(base, "Test my policy.")["proposal"]
    wait_for_run(base, approve(base, first))
    folder = tmp_path / "runs" / f"R1-{first['digest'][:8]}"
    files = {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    assert {folder / "report.json", folder / "report.md"} <= set(files)

    assert new_run(base, confirm=True)[0] == 200
    second = message(base, "Test my policy.")["proposal"]
    run_id = approve(base, second)
    wait_for_run(base, run_id)

    assert run_id == "R2" and conversation(base)["runs"][0]["folder"] == str(tmp_path / "runs" / f"R2-{second['digest'][:8]}")
    assert {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()} == files


def test_new_run_does_not_ask_when_the_conversation_is_empty(ui):
    base, _ = ui({}, say("Hello."))

    assert new_run(base) == (200, {"conversation": {"phase": "setup", "machine": None, "model": None, "runs": []}})

    message(base, "Hello.")
    assert new_run(base)[0] == 409  # nothing was run and nothing waits, but there is a conversation to lose


def test_new_run_is_refused_while_the_agent_is_answering_even_in_a_conversation_with_nothing_else_in_it(ui):
    answer, release = held(say("Hello."))
    base, app = ui({}, answer)
    turn = threading.Thread(target=message, args=(base, "Hello."))
    turn.start()
    try:
        until(lambda: app.session.llm.calls)
        why = refused(base)
    finally:
        release.set()
        turn.join(30)

    assert why == "New run waits for the agent, which is answering"
    assert new_run(base, confirm=True)[0] == 200


def test_new_run_is_refused_while_the_agent_writes_the_proposal_after_use_these(ui, remote, tmp_path):
    answer, release = held(say("Here it is."))
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."), answer)
    form = message(base, "Run the testbed on arm-policy.")["form"]
    turn = threading.Thread(target=http, args=("POST", base + "/api/interview", {"form": form["id"], "answers": ANSWERS}))
    turn.start()
    try:
        until(lambda: len(app.session.llm.calls) == 3)
        why = refused(base)
    finally:
        release.set()
        turn.join(30)

    assert why == "New run waits for the agent, which is answering"


def test_new_run_is_refused_while_an_approved_command_is_running_and_until_the_agent_has_read_its_output(
        ui, remote, tmp_path):
    started, ends = tmp_path / "started", tmp_path / "ends"
    command = f'touch "{started}"; while [ ! -e "{ends}" ]; do sleep 0.05; done; echo cuda/12.1'
    answer, release = held(say("CUDA 12.1."))
    base, app = ui(registry(tmp_path), propose_command(command), say("Run it?"), answer, say("Hello."))
    [card] = message(base, "Which CUDA versions are there?")["commands"]
    ran = []
    turn = threading.Thread(target=lambda: ran.append(
        http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})))
    turn.start()
    try:
        until(started.exists)
        running = refused(base)
        ends.write_text("")
        until(lambda: len(app.session.llm.calls) == 3)
        reading = refused(base)
    finally:
        ends.write_text("")
        release.set()
        turn.join(30)

    assert running == "New run waits for command C1, which is running"
    assert reading == "New run waits for the agent, which is answering"
    [(status, answered)] = ran
    assert status == 200 and answered["reply"] == "CUDA 12.1."
    assert new_run(base, confirm=True)[0] == 200
    message(base, "Hello.")
    assert "cuda/12.1" not in str(app.session.llm.calls[-1]["messages"])


def held_ssh(remote, tmp_path):
    """From now on, every call to the fake remote machine waits there; returns (what tells that one has started, what
    lets them go on)."""
    started, go_on = tmp_path / "ssh-started", tmp_path / "ssh-go-on"
    (remote.bin / "ssh").rename(remote.bin / "ssh-itself")
    ssh = remote.bin / "ssh"
    ssh.write_text(f'#!/bin/sh\ntouch "{started}"\nwhile [ ! -e "{go_on}" ]; do sleep 0.05; done\n'
                   f'exec "{remote.bin / "ssh-itself"}" "$@"\n')
    ssh.chmod(0o755)
    return started, go_on


def test_new_run_works_while_a_fetch_is_copying_the_question_says_so_and_the_fetch_finishes(ui, remote, tmp_path):
    run = remote_request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"],
                         metadata={"reasons": {"sensor-offset": "a check"}})
    base, app = ui(registry(tmp_path, scheduler="none"), call("propose_request", request=run),
                   say("Approve it to run."), say("Explained."))
    run_id = approve(base, message(base, "Test my cluster model.")["proposal"])
    files = wait_for_run(base, run_id, timeout=90)["report"]["remote_files"]
    folder = conversation(base)["runs"][0]["folder"]
    wanted = next(f for f in files if f["size"])
    card = http("POST", f"{base}/api/runs/{run_id}/fetch", {"path": wanted["path"]})[1]["command"]
    asked_before = new_run(base)[1]["question"]
    started, go_on = held_ssh(remote, tmp_path)
    ran = []
    fetch = threading.Thread(target=lambda: ran.append(
        http("POST", base + "/api/commands/run", {"command": card["id"], "digest": card["digest"]})))
    fetch.start()
    try:
        until(started.exists)
        asked = new_run(base)[1]["question"]
        status, answer = new_run(base, confirm=True)
    finally:
        go_on.write_text("")
        fetch.join(30)

    assert (asked_before["waiting"], asked_before["copying"]) == ({"proposal": None, "command": card["id"]}, [])
    assert (asked["waiting"], asked["copying"]) == (NOTHING_WAITS, [card["id"]])
    assert status == 200, answer
    [(status, done)] = ran
    assert status == 200 and done["command"]["state"] == "ran"
    assert (Path(folder) / done["command"]["result"]["saved_to"]).read_bytes() == Path(wanted["path"]).read_bytes()
    assert http("GET", base + "/api/state")[1]["commands"] == []  # it stays out of the new conversation


def test_new_run_asks_when_a_failed_turn_has_left_only_a_command_that_waits(ui, remote, tmp_path):
    base, _ = ui(registry(tmp_path), propose_command("nvidia-smi"), fails)
    assert http("POST", base + "/api/message", {"text": "Look at the GPUs."})[0] == 502

    status, answer = new_run(base)

    assert status == 409 and answer["question"]["waiting"] == {"proposal": None, "command": "C1"}


@pytest.mark.parametrize("arrives", [
    [call("propose_request", request=request()), say("Approve it to run.")],
    [propose_command("nvidia-smi"), say("Run it?")],
    [interview(), say("Fill in the form.")]], ids=["a proposal", "a command", "a form"])
def test_a_confirmation_of_a_question_from_before_something_arrived_clears_nothing_and_asks_again(
        ui, remote, tmp_path, arrives):
    base, _ = ui(registry(tmp_path), say("Hello."), *arrives)
    message(base, "Hello.")
    first = new_run(base)[1]
    message(base, "Go on.")
    before = http("GET", base + "/api/state")[1]

    status, answer = new_run(base, confirm=True, asked=first["asked"])

    assert status == 409 and http("GET", base + "/api/state")[1] == before
    assert answer["question"]["waiting"] == {"proposal": before["proposal"] and before["proposal"]["id"],
                                             "command": before["commands"][0]["id"] if before["commands"] else None}
    assert answer["asked"] != first["asked"]
    assert new_run(base, confirm=True, asked=answer["asked"])[0] == 200


def test_only_an_exact_confirmation_that_says_what_was_asked_clears_the_conversation(ui):
    base, _ = ui({}, say("Hello."))
    message(base, "Hello.")
    before = http("GET", base + "/api/state")[1]
    question = new_run(base)
    asked = question[1]["asked"]

    for body in ({"confirm": 1, "asked": asked}, {"confirm": "true", "asked": asked}, {"confirm": [True], "asked": asked},
                 {"confirm": False, "asked": asked}, {"asked": asked}, {"confirm": True, "asked": None},
                 {"confirm": True, "asked": True}, {"confirm": True, "asked": "0" * 64}):
        assert http("POST", base + "/api/new-run", body) == question, body
    assert http("POST", base + "/api/new-run", {"confirm": True}) == question

    assert http("GET", base + "/api/state")[1] == before
    assert new_run(base, confirm=True, asked=asked)[0] == 200


def test_a_proposal_after_new_run_still_records_who_asked_for_it(tmp_path):
    app = ChatApp(ScriptedLLM(say("Hello."), call("propose_request", request=request()), say("Approve it to run.")),
                  out_dir=tmp_path / "runs", requester="dekel")
    server = make_server(app, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        message(base, "Hello.")
        assert new_run(base, confirm=True)[0] == 200

        proposal = message(base, "Test my policy.")["proposal"]
    finally:
        server.shutdown()
        server.server_close()

    assert json.loads(proposal["text"])["metadata"]["requested_by"] == "dekel"


def test_after_new_run_another_machine_and_another_model_type_are_accepted_and_can_be_approved(
        ui, remote, tmp_path, monkeypatch):
    first, other = process_request(program(tmp_path, STILL, "model.py")), vla(tmp_path)
    base, app = ui(registry(tmp_path, scheduler="none"), interview(), say("Fill in the form."),
                   call("propose_request", request=first), say("Approve it to run."),
                   call("propose_request", request=other), say("It was refused."),
                   call("propose_request", request=on_lab_gpu(tmp_path)), say("Approve it to run."),
                   call("propose_request", request=other), say("Approve it to run."))
    ran = []

    def run_request(run, *args, **kwargs):
        ran.append(run["model_type"])
        raise RuntimeError("the test needs no report")

    monkeypatch.setattr(agent, "run_request", run_request)
    run_from_an_interview(base, first)
    assert "start it with New run" in refusal(message(base, "Now test my VLA."))

    assert new_run(base, confirm=True)[0] == 200
    on_another_machine = message(base, "Test the one on lab-gpu.")
    of_another_type = message(base, "No, test my VLA.")

    for turn in (on_another_machine, of_another_type):
        assert turn["proposal"], turn["tools"]
    wait_for_run(base, approve(base, of_another_type["proposal"]))
    assert ran == ["control-policy", "vla"]
    [run] = conversation(base)["runs"]
    assert (run["id"], run["machine"], run["model"]["type"]) == ("R2", "this computer", "vla")

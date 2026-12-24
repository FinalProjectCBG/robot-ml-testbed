"""Ticket 71 at the chat UI's HTTP API: after New run, nothing left from the old conversation acts on the new one.

The scripted LLM and the fake remote machine are those of the other tests.
"""
from test_chat_agent import call, request, say
from test_chat_ui import http
from test_conversation_context import message, propose_command
from test_new_run import new_run
from test_remote_runs import private_secrets, registry, remote  # noqa: F401  (two fixtures)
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

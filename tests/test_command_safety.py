"""Review round 1 (security and robustness) of command approval (ticket 43, ADR 0005).

Tests drive the chat UI's HTTP API with the scripted LLM and the fake remote machine of the ticket 42 tests.
"""
import json

import pytest

from testbed import secrets
from testbed.commands import MAX_OUTPUT
from test_chat_agent import say
from test_chat_ui import http
from test_command_approval import FAKE_SECRET, agent_saw, propose, run_once
from test_remote_machines import machine, private_secrets, remote, ui  # noqa: F401  (fixtures)


def run_cat(ui, remote, content):
    """Run `cat` of a remote file holding `content` once; returns (what the page got, what the agent got)."""
    (remote.home / "out.txt").write_text(content)
    base, llm, _ = ui([machine()], propose("cat ~/out.txt"), say("Run it?"), say("Done."))
    _, turn = http("POST", base + "/api/message", {"text": "Show the file."})
    _, done = run_once(base, turn["commands"][0])
    return done, agent_saw(llm)


def no_part_of_the_secret(*shown):
    text = json.dumps(shown, ensure_ascii=False)
    return not any(FAKE_SECRET[:n] in text for n in range(6, len(FAKE_SECRET) + 1))


@pytest.mark.parametrize("content", [
    "é" * 10017 + FAKE_SECRET + "\n",  # more bytes than characters: the byte cut falls inside what is shown
    FAKE_SECRET * 900 + FAKE_SECRET + "\n",  # blanked values are shorter than the values: the same
], ids=["multibyte", "blanked-shorter"])
def test_a_secret_cut_by_the_end_of_the_captured_output_shows_no_part_of_its_value(ui, remote, content):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)

    done, seen = run_cat(ui, remote, content)

    assert done["command"]["result"]["truncated"] is True and seen["truncated"] is True
    assert no_part_of_the_secret(done, seen)


def test_a_secret_just_before_the_shown_limit_is_blanked_whole_and_the_output_is_shown_up_to_the_limit(ui, remote):
    secrets.set_secret("FAKE_API_KEY", FAKE_SECRET)

    done, seen = run_cat(ui, remote, "a" * (MAX_OUTPUT - 10) + FAKE_SECRET + "b" * 100)

    expected = ("a" * (MAX_OUTPUT - 10) + "[secret FAKE_API_KEY]")[:MAX_OUTPUT]
    assert done["command"]["result"]["output"] == expected and seen["output"] == expected
    assert no_part_of_the_secret(done, seen)


def test_a_command_that_cannot_be_run_is_marked_failed_the_agent_is_told_and_it_never_runs_after(
        ui, remote, tmp_path, monkeypatch):
    base, llm, _ = ui([machine()], propose("nvidia-smi"), say("Run it?"), say("It could not run."))
    _, turn = http("POST", base + "/api/message", {"text": "Check the GPUs."})
    card = turn["commands"][0]
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))  # no ssh here

    status, done = run_once(base, card)

    assert status == 200
    shown = done["command"]
    assert shown["state"] == "failed" and "could not be run" in shown["result"]["note"]
    assert "could not be run" in json.dumps(agent_saw(llm)) and done["reply"] == "It could not run."
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "failed"
    assert run_once(base, card)[0] == 400
    assert http("POST", base + "/api/commands/reject", {"command": card["id"]})[0] == 400
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "failed"


def test_a_command_that_ran_cannot_be_rejected_after(ui, remote):
    base, llm, _ = ui([machine()], propose("echo hello"), say("Run it?"), say("It said hello."))
    _, turn = http("POST", base + "/api/message", {"text": "Say hello."})
    card = turn["commands"][0]
    run_once(base, card)
    calls = len(llm.calls)

    status, body = http("POST", base + "/api/commands/reject", {"command": card["id"]})

    assert status == 400 and "no longer waiting" in body["error"]
    _, state = http("GET", base + "/api/state")
    assert state["commands"][0]["state"] == "ran" and state["commands"][0]["result"]["output"] == "hello\n"
    assert len(llm.calls) == calls  # the agent is not told it never ran


def test_a_secret_exactly_as_long_as_the_shortest_blanked_value_is_refused_in_a_command(ui, remote):
    short = "k" * secrets.MIN_LENGTH  # made up, as short as a secret may be
    secrets.set_secret("SHORT_KEY", short)
    base, llm, _ = ui([machine()], propose(f"curl -H 'X-Key: {short}' https://example.org"), say("Not proposed."))

    _, turn = http("POST", base + "/api/message", {"text": "Call the API."})

    assert turn["commands"] == []
    assert "SHORT_KEY" in llm.calls[-1]["messages"][-1]["content"][0]["content"]


def test_one_commands_approval_never_runs_the_same_text_proposed_for_another_machine(ui, remote):
    base, _, _ = ui([machine(), machine("cluster")], propose("echo hello"), say("Here?"),
                    propose("echo hello", machine_name="cluster"), say("Or there?"))
    _, first = http("POST", base + "/api/message", {"text": "Say hello on lab-gpu."})
    _, second = http("POST", base + "/api/message", {"text": "Say hello on the cluster instead."})
    here, there = first["commands"][0], second["commands"][0]

    status, body = http("POST", base + "/api/commands/run", {"command": there["id"], "digest": here["digest"]})

    assert here["command"] == there["command"] and here["digest"] != there["digest"]
    assert status == 400 and "does not match" in body["error"]
    assert remote.calls() == []

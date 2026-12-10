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

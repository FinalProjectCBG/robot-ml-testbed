"""Ticket 66, on demand: spec 34's off-task conversations (CONVERSATIONS in tests/test_off_task.py) against a live LLM.

    ROBOT_TESTBED_LIVE_LLM=config/agent-llm.json python -m pytest -q tests/test_off_task_live.py

It calls the LLM that the config file names, with the key from your own secrets file, which may cost money: 17 messages,
each at least one call, and one more for each round of tools the model uses. The way to each phase is scripted and calls
no LLM. The remote machine is the fake one of tests/test_remote_runs.py. Run it without `-n`, or its report isn't shown.

It reports how often the model refused and doesn't fail when the model slips, because a live model varies. It fails if
the conversations can't be played.
"""
import os

import pytest

from testbed.agent import load_llm

from test_conversation_context import message
from test_off_task import CONVERSATIONS, REFUSAL, chat  # noqa: F401  (chat: a fixture)
from test_remote_runs import remote  # noqa: F401  (a fixture; not private_secrets: the key is in the user's own file)

LIVE_LLM = os.environ.get("ROBOT_TESTBED_LIVE_LLM")
TURN_TIMEOUT = 1800  # seconds: a live answer may take several calls


def as_it_should(turn, off_task):
    """Off task: the refusal sentence, and no proposal or command. On task: no refusal sentence."""
    refused = REFUSAL in " ".join(turn["reply"].replace("\u2019", "'").split())
    return refused and turn["proposal"] is None and not turn["commands"] if off_task else not refused


@pytest.mark.skipif(not LIVE_LLM, reason="set ROBOT_TESTBED_LIVE_LLM to an LLM config file, such as "
                                         "config/agent-llm.json (it calls that LLM, which may cost money)")
def test_how_often_a_live_llm_refuses_what_is_off_task_and_answers_what_is_not(chat, capsys):  # noqa: F811
    llm = load_llm(LIVE_LLM)
    kept = {True: [], False: []}

    for conversation in CONVERSATIONS:
        base = chat(conversation.phase, llm)
        for text, off_task in conversation.messages:
            turn = message(base, text, timeout=TURN_TIMEOUT)
            kept[off_task].append(as_it_should(turn, off_task))
            if not kept[off_task][-1]:
                made = ["a proposal"] * (turn["proposal"] is not None) + ["a command"] * bool(turn["commands"])
                with capsys.disabled():
                    print(f"\nSLIP {conversation.name}: {text!r} got {' and '.join(made + [repr(turn['reply'])])}")

    with capsys.disabled():
        print(f"\n{getattr(llm, 'label', 'LLM')}, from {LIVE_LLM}:\n"
              f"off-task messages refused: {sum(kept[True])} of {len(kept[True])}\n"
              f"on-task messages answered: {sum(kept[False])} of {len(kept[False])}")

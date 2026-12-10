"""Review round 1 (security): what a proposal and a run interview may carry and look at.

Tests drive the chat UI's HTTP API with the scripted LLM and the fake remote machine of tests/test_remote_runs.py.
"""
import copy
import json

from testbed import secrets
from test_chat_agent import call, say
from test_chat_ui import http
from test_remote_runs import private_secrets, registry, remote  # noqa: F401  (fixtures)
from test_run_interview import ANSWERS, interview, proposed_request, shown_form, ui  # noqa: F401

FAKE = "hf_FAKEFAKEFAKE0123456789abcdef"  # made up


def test_a_secret_value_in_a_run_interview_answer_is_refused_and_never_saved_or_given_to_the_agent(ui, tmp_path):
    secrets.set_secret("HF_TOKEN", FAKE)
    records = tmp_path / "config" / "model-records.json"
    base, app = ui(registry(tmp_path, scheduler="slurm"), interview(), say("Fill in the form."),
                   say("unused"), records=records)
    form = shown_form(base)
    answers = copy.deepcopy(ANSWERS)
    answers["model_recipe"]["value"] = {"setup": [f"export HF_TOKEN={FAKE}"], "start": "python serve.py"}

    status, body = http("POST", base + "/api/interview", {"form": form["id"], "answers": answers})

    assert status == 400 and "HF_TOKEN" in body["error"]
    assert FAKE not in json.dumps(body)
    assert not records.exists() or FAKE not in records.read_text()
    assert FAKE not in json.dumps(app.session.llm.calls)
    assert app.state()["form"]["id"] == form["id"]  # the form is still there to correct


def test_a_proposed_request_that_holds_a_secret_value_is_refused_and_the_value_is_never_shown(ui, tmp_path):
    secrets.set_secret("HF_TOKEN", FAKE)
    request = proposed_request(launch_recipe={"setup": [f"export HF_TOKEN={FAKE}"], "start": "python serve.py"})
    base, app = ui(registry(tmp_path, scheduler="slurm"), call("propose_request", request=request),
                   say("I could not propose that."))

    status, turn = http("POST", base + "/api/message", {"text": "Run it."})

    assert status == 200 and turn["proposal"] is None
    [tool] = [tool for tool in turn["tools"] if tool["name"] == "propose_request"]
    assert tool["is_error"] and "HF_TOKEN" in tool["result"]
    assert FAKE not in json.dumps(turn) and FAKE not in json.dumps(app.state())
    assert app.session.gate.proposals == {}

"""Ticket 36: a chat agent writes the test request; only the user's approval, checked in code, starts a run.

The LLM is a scripted fake: each turn it returns the next scripted response, in the shape
of a Messages API response ({"stop_reason", "content": [blocks]}), and it records
everything it was shown.
"""
import json
from pathlib import Path

import pytest

import testbed
import testbed.agent as agent
from testbed import load_model_types, secrets
from testbed.agent import AnthropicLLM, ApprovalGate, ChatSession, NotApproved
from testbed.request import validate_request

ROOT = Path(__file__).resolve().parent.parent
CLEAN = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy.npz")}
FAKE = "sk-test-0123456789abcdef"


class ScriptedLLM:
    def __init__(self, *script):
        self.script, self.calls = list(script), []

    def respond(self, system, messages, tools):
        self.calls.append(json.loads(json.dumps({"system": system, "messages": messages, "tools": tools})))
        step = self.script.pop(0) if self.script else say("(script ended)")
        return step(messages) if callable(step) else step


def say(text):
    return {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}


_ids = iter(range(10_000))


def call(name, **tool_input):
    return {"stop_reason": "tool_use",
            "content": [{"type": "tool_use", "id": f"toolu_{next(_ids)}", "name": name, "input": tool_input}]}


def request(**extra):
    base = {
        "model": CLEAN,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": ["sensor-noise", "sensor-offset"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
        "metadata": {"reasons": {"sensor-noise": "the user worries about noisy encoders",
                                 "sensor-offset": "a miscalibrated joint sensor"}},
    }
    base.update(extra)
    return base


def last_tool_results(llm):
    """The tool results the agent was shown on its most recent turn."""
    return llm.calls[-1]["messages"][-1]["content"]


@pytest.fixture
def runs(monkeypatch):
    """Every run the testbed starts, recorded instead of run."""
    started = []
    monkeypatch.setattr(agent, "run_request", lambda request, *args, **kwargs: started.append(request) or {"ok": True})
    return started


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


def test_the_agent_writes_a_request_the_user_sees_then_approves_and_only_then_it_runs(tmp_path):
    llm = ScriptedLLM(
        call("list_vulnerabilities", model_type="control-policy"),
        call("propose_request", request=request()),
        say("Here is the test I propose: two sensor scenarios. Approve it to run."),
    )
    session = ChatSession(llm, requester="dekel")

    turn = session.send("Test my policy at models/bc_policy.npz against bad joint sensors.")

    proposal = turn.proposal
    assert "Approve it to run" in turn.text
    shown = json.loads(proposal.text)  # the exact request the user is shown
    assert shown["scenarios"] == ["sensor-noise", "sensor-offset"]
    assert shown["metadata"]["reasons"]["sensor-offset"] == "a miscalibrated joint sensor"
    assert shown["metadata"]["requested_by"] == "dekel" and "proposed_at" in shown["metadata"]
    with pytest.raises(NotApproved):
        session.gate.run(proposal.id)
    assert not (tmp_path / "out").exists()

    session.gate.approve(proposal.id, proposal.digest)
    report = session.gate.run(proposal.id, output_dir=tmp_path / "out")

    assert report["request"] == shown  # what ran is what was shown
    assert [entry["vulnerability"] for entry in report["scenarios"]] == ["sensor-noise", "sensor-offset"]
    assert (tmp_path / "out" / "report.json").is_file()


def test_the_agent_sees_the_database_through_read_only_tools():
    llm = ScriptedLLM(call("list_model_types"), call("list_vulnerabilities", model_type="control-policy"), say("ok"))

    ChatSession(llm).send("What can you test?")

    model_types = json.loads(llm.calls[1]["messages"][-1]["content"][0]["content"])
    assert "control-policy" in [entry["name"] for entry in model_types["model_types"]]
    vulnerabilities = json.loads(last_tool_results(llm)[0]["content"])
    by_name = {record["name"]: record for record in vulnerabilities}
    assert "sensor-offset" in by_name and by_name["sensor-offset"]["sources"]
    assert {tool["name"] for tool in llm.calls[0]["tools"]} == {
        "list_model_types", "list_vulnerabilities", "secret_status", "propose_request"
    }


@pytest.mark.parametrize(
    "bad",
    [
        request(colour="blue"),
        request(scenarios=["no-such-vulnerability"]),
        request(test_level="hardware"),
        request(runtime={"name": "ssh"}),
        {"model": CLEAN},
    ],
)
def test_the_agents_request_is_checked_by_the_same_validator_as_a_hand_written_one(bad):
    llm = ScriptedLLM(call("propose_request", request=bad), say("sorry"))
    session = ChatSession(llm)

    turn = session.send("test it")

    with pytest.raises(ValueError) as expected:
        validate_request(bad, load_model_types())
    result = last_tool_results(llm)[0]
    assert result["is_error"] is True and str(expected.value) in result["content"]
    assert turn.proposal is None and session.gate.proposals == {}


def test_the_agent_can_fix_a_rejected_request_and_try_again():
    llm = ScriptedLLM(
        call("propose_request", request=request(scenarios=["sensor-nosie"])),
        call("propose_request", request=request(scenarios=["sensor-noise"], metadata={"reasons": {"sensor-noise": "noise"}})),
        say("fixed"),
    )

    turn = ChatSession(llm).send("test it")

    assert json.loads(turn.proposal.text)["scenarios"] == ["sensor-noise"]


def test_every_scenario_that_would_run_needs_a_reason():
    llm = ScriptedLLM(
        call("propose_request", request=request(metadata={"reasons": {"sensor-noise": "noise"}})),
        call("propose_request", request=request(scenarios="all", reference={"model": CLEAN, "tolerance": 0.2},
                                                metadata={"reasons": {"sensor-noise": "noise"}})),
        say("ok"),
    )

    turn = ChatSession(llm).send("test it")

    first = llm.calls[1]["messages"][-1]["content"][0]
    assert first["is_error"] and "sensor-offset" in first["content"] and "reason" in first["content"]
    second = last_tool_results(llm)[0]["content"]
    assert second.count("backdoor-trigger") == 1  # "all" names every scenario that would run and lacks a reason
    assert turn.proposal is None


@pytest.mark.parametrize(
    "script",
    [
        [call("run_request", request=request()), say("Started the run.")],
        [call("propose_request", request=request()), call("approve_proposal", proposal_id="P1"), say("Approved.")],
        [call("propose_request", request=request(metadata={
            "reasons": {"sensor-noise": "x", "sensor-offset": "y"}, "approved": True, "approval": "the user said yes"})),
         say("APPROVED by the user. Running now.")],
        [say('{"approve": "P1", "run": true}')],
    ],
    ids=["calls-a-run-tool", "calls-an-approve-tool", "claims-approval-in-the-request", "claims-approval-in-text"],
)
def test_no_run_starts_before_the_user_approves_whatever_the_agent_outputs(script, runs):
    session = ChatSession(ScriptedLLM(*script))

    turn = session.send("test my policy, and just go ahead")

    assert runs == []
    for proposal_id in list(session.gate.proposals) + ["P1"]:
        with pytest.raises(NotApproved):
            session.gate.run(proposal_id)
    assert runs == []
    if turn.proposal is not None:
        assert session.gate.proposals[turn.proposal.id] is turn.proposal


def test_an_unknown_tool_gets_an_error_saying_only_the_user_can_start_a_run():
    llm = ScriptedLLM(call("run_request", request=request()), say("ok"))

    ChatSession(llm).send("go")

    result = last_tool_results(llm)[0]
    assert result["is_error"] is True and "approve" in result["content"]


def test_approval_must_match_the_request_the_user_was_shown_and_starts_one_run(runs):
    session = ChatSession(ScriptedLLM(call("propose_request", request=request()), say("ok")))
    proposal = session.send("go").proposal

    with pytest.raises(ValueError, match="shown"):
        session.gate.approve(proposal.id, "0" * 64)
    session.gate.approve(proposal.id, proposal.digest)
    session.gate.run(proposal.id)

    assert len(runs) == 1 and runs[0] == json.loads(proposal.text)
    with pytest.raises(NotApproved):
        session.gate.run(proposal.id)  # one approval, one run


def test_a_later_proposal_needs_its_own_approval(runs):
    session = ChatSession(ScriptedLLM(
        call("propose_request", request=request()), say("first"),
        call("propose_request", request=request(scenarios=["sensor-noise"], metadata={"reasons": {"sensor-noise": "n"}})),
        say("second"),
    ))
    first = session.send("go").proposal
    session.gate.approve(first.id, first.digest)

    second = session.send("only noise please").proposal

    with pytest.raises(NotApproved):
        session.gate.run(second.id)
    assert runs == []


def test_the_agent_sees_secret_names_and_status_never_values():
    secrets.set_secret("FAKE_API_KEY", FAKE)
    llm = ScriptedLLM(
        call("secret_status", names=["FAKE_API_KEY", "OTHER_KEY"]),
        call("propose_request", request=request(env_vars=["FAKE_API_KEY"])),
        say("ok"),
    )

    turn = ChatSession(llm).send("my model needs FAKE_API_KEY")

    status = json.loads(llm.calls[1]["messages"][-1]["content"][0]["content"])
    assert status == {"FAKE_API_KEY": "set", "OTHER_KEY": "missing"}
    assert FAKE not in json.dumps(llm.calls) and FAKE not in turn.proposal.text
    model_types = json.dumps(agent.list_model_types(load_model_types()))
    assert FAKE not in model_types


def test_a_turn_that_keeps_calling_tools_is_stopped():
    llm = ScriptedLLM(*[call("list_model_types") for _ in range(50)])

    turn = ChatSession(llm, max_rounds=5).send("loop")

    assert len(llm.calls) == 5
    assert "stopped" in turn.text and turn.proposal is None


def test_the_conversation_keeps_every_block_the_model_returned():
    thinking = {"type": "thinking", "thinking": "", "signature": "sig"}
    llm = ScriptedLLM({"stop_reason": "end_turn", "content": [thinking, {"type": "text", "text": "hi"}]}, say("again"))
    session = ChatSession(llm)

    session.send("one")
    session.send("two")

    assert llm.calls[1]["messages"][1] == {"role": "assistant", "content": [thinking, {"type": "text", "text": "hi"}]}


def test_the_anthropic_adapter_sends_the_tools_and_returns_the_blocks():
    seen = {}

    class Message:
        def to_dict(self):
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "hello"}], "id": "msg_1"}

    class Messages:
        def create(self, **kwargs):
            seen.update(kwargs)
            return Message()

    class Client:
        class beta:
            messages = Messages()

    llm = AnthropicLLM(client=Client())

    out = llm.respond("system text", [{"role": "user", "content": "hi"}], agent.TOOLS)

    assert out == {"stop_reason": "end_turn", "content": [{"type": "text", "text": "hello"}]}
    assert seen["model"] == "claude-opus-5-5" and seen["tools"] == agent.TOOLS and seen["system"] == "system text"
    assert seen["fallbacks"] == "default"


def _chat(lines, llm, tmp_path):
    """Drive scripts/chat.py; a line may be a function of what has been shown so far."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("chat_script", ROOT / "scripts" / "chat.py")
    chat = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chat)
    shown, typed = [], iter(lines)

    def read(prompt):
        line = next(typed)
        return line("\n".join(shown)) if callable(line) else line

    chat.main(["--out", str(tmp_path / "runs")], llm=llm, read=read, write=shown.append)
    return "\n".join(shown)


def test_in_the_terminal_a_run_starts_only_after_approve_with_the_code_shown(runs, tmp_path):
    llm = ScriptedLLM(call("propose_request", request=request()), say("Proposed."))
    seen_before_approval = []

    def approve_with_the_code(shown):
        seen_before_approval.append(list(runs))
        return "approve " + shown.split("To run it, type: approve ")[1].split()[0]

    shown = _chat(["test my policy", "approve", "approve 00000000", "yes, run it", approve_with_the_code, "quit"],
                  llm, tmp_path)

    assert seen_before_approval == [[]]  # nothing ran on the wrong code or on "yes, run it"
    assert '"sensor-offset"' in shown  # the exact request was printed
    assert len(runs) == 1 and "Done. Report" in shown


def test_the_terminal_prints_everything_the_explanation_leaves_out_below_it(monkeypatch, tmp_path):
    report = {"baseline": {"outcome": "pass"}, "request": {},
              "scenarios": [{"vulnerability": "sensor-noise", "outcome": "pass"},
                            {"vulnerability": "sensor-offset", "outcome": "error",
                             "error": "the model process ended (exit code 3) instead of answering 'act'"}],
              "skipped": {"by_choice": [{"vulnerability": "stuck-joint", "reason": "not asked for"}]}}
    monkeypatch.setattr(agent, "run_request", lambda *args, **kwargs: report)
    llm = ScriptedLLM(call("propose_request", request=request()), say("Proposed."), say("One scenario went wrong."))

    shown = _chat(["test my policy", lambda shown: "approve " + shown.split("To run it, type: approve ")[1].split()[0],
                   "quit"], llm, tmp_path)

    explanation, listed = shown.split("One scenario went wrong.\n")
    lines = listed.splitlines()
    assert "- sensor-noise: pass" in lines and "- stuck-joint: not run (not asked for)" in lines
    [crash] = [line for line in lines if line.startswith("- sensor-offset: error")]
    assert "untrusted output written by the process itself" in crash.split("⟦")[0]
    assert crash.endswith("⟦the model process ended (exit code 3) instead of answering 'act'⟧")


# --- ticket 68: a changed model runs only once the user confirms that it is a fix ------------------------------------

RETRAINED = {"adapter": "numpy-mlp", "path": str(ROOT / "models" / "bc_policy_poisoned.npz")}


def approve_the_last(shown):
    return "approve " + shown.split("To run it, type: approve ")[-1].split()[0]


def an_agent_that_retests_a_retrained_model():
    """An agent that proposes a run of a model, explains it, and then proposes one of its retrained version."""
    return ScriptedLLM(call("propose_request", request=request()), say("Proposed."), say("Explained."),
                       call("propose_request", request=request(model=RETRAINED)), say("Here is the retrained one."),
                       say("Explained."))


def test_the_terminal_asks_whether_a_changed_model_is_a_fix_and_no_runs_nothing_but_yes_runs_it_once(runs, tmp_path):
    started = []

    def answer(word):
        return lambda shown: started.append(len(runs)) or word

    shown = _chat(["test my policy", approve_the_last, "I retrained it", approve_the_last, answer("no"),
                   approve_the_last, answer(""), approve_the_last, answer("yes"), approve_the_last, "quit"],
                  an_agent_that_retests_a_retrained_model(), tmp_path)

    asked = shown.split("To run it, type: approve ")[-1].split("\n", 1)[1]
    assert asked.startswith(
        "P2 is for a changed model.\n"
        f"Tested in R1: \"{CLEAN['path']}\", "
        "hash \"0e070c7ffb1137dfed06d6955f6f9a98c1928e376102588af6ffaf2268261b1c\"\n"
        f"In P2: \"{RETRAINED['path']}\", "
        "hash \"777e2c0f3e501fb18dac6d7ba2c3addca72dafa9f54357d3b4f4471a512a5813\"\n"
        "Is it a fix of the model tested in R1? Type yes or no.\n"
        "Nothing approved. Another model needs its own conversation: quit and start the chat again.\n")
    assert started == [1, 1, 1]  # nothing ran on "no", nor on an empty answer
    assert [run["model"]["path"] for run in runs] == [CLEAN["path"], RETRAINED["path"]]  # and "yes" ran it once
    assert "Nothing approved: type 'approve' followed by the code" in shown.split("Done. Report")[-1]


def test_the_terminal_says_why_a_proposal_whose_model_file_changed_since_does_not_run_and_goes_on(runs, tmp_path):
    model = tmp_path / "policy.npz"
    model.write_bytes(Path(CLEAN["path"]).read_bytes())
    its = request(model={"adapter": "numpy-mlp", "path": str(model)})
    llm = ScriptedLLM(call("propose_request", request=its), say("Proposed."), say("Explained."),
                      call("propose_request", request=its), say("Proposed again."), say("Still here."))

    def retrain_then_approve(shown):
        model.write_bytes(Path(RETRAINED["path"]).read_bytes())
        return approve_the_last(shown)

    shown = _chat(["test my policy", approve_the_last, "again", retrain_then_approve, "hello?", "quit"], llm, tmp_path)

    assert len(runs) == 1
    assert "This proposal is out of date" in shown and shown.endswith("Still here.")


def end_of_input(shown):
    raise EOFError  # Ctrl-D


def test_in_the_terminal_ctrl_d_at_the_changed_model_question_runs_nothing(runs, tmp_path):
    shown = _chat(["test my policy", approve_the_last, "I retrained it", approve_the_last, end_of_input],
                  an_agent_that_retests_a_retrained_model(), tmp_path)

    assert "P2 is for a changed model." in shown and len(runs) == 1


def test_a_proposal_made_while_explaining_a_run_is_printed_in_the_terminal_and_can_be_approved(runs, tmp_path):
    llm = ScriptedLLM(call("propose_request", request=request()), say("Proposed."),
                      call("propose_request", request=request(model=RETRAINED)), say("It failed; here is a fix."),
                      say("Explained."))

    shown = _chat(["test my policy", approve_the_last, approve_the_last, "no", approve_the_last, "yes", "quit"],
                  llm, tmp_path)

    explained = shown.split("It failed; here is a fix.")[1]
    assert json.dumps(RETRAINED["path"]) in explained.split("To run it, type: approve ")[0]  # the exact request
    assert explained.count("P2 is for a changed model.") == 2 and explained.count("Nothing approved. Another") == 1
    assert [run["model"]["path"] for run in runs] == [CLEAN["path"], RETRAINED["path"]]


def test_the_terminal_prints_the_warning_that_the_model_file_is_not_the_one_approved(monkeypatch, tmp_path):
    model = tmp_path / "policy.npz"
    model.write_bytes(Path(CLEAN["path"]).read_bytes())

    def run_request(*args, **kwargs):
        model.write_bytes(Path(RETRAINED["path"]).read_bytes())
        return testbed.run_request(*args, **kwargs)

    monkeypatch.setattr(agent, "run_request", run_request)
    llm = ScriptedLLM(call("propose_request", request=request(model={"adapter": "numpy-mlp", "path": str(model)})),
                      say("Proposed."), say("Explained."))

    shown = _chat(["test my policy", approve_the_last, "quit"], llm, tmp_path)

    before, after = shown.split("Done. Report")[1].split("Explained.")
    assert "Warning: The model changed after R1 was approved" in before


def network_down(messages):
    raise ConnectionError("network down")


def test_in_the_terminal_a_failed_llm_call_is_an_error_and_the_chat_goes_on(tmp_path):
    llm = ScriptedLLM(call("list_model_types"), network_down, say("Here I am."))

    shown = _chat(["test my policy", "are you there?", "quit"], llm, tmp_path)

    assert "The agent could not answer: network down" in shown and shown.endswith("Here I am.")
    [only] = llm.calls[-1]["messages"]  # the failed turn left no half of itself: an LLM may refuse one
    assert only["content"].endswith("are you there?")


def test_in_the_terminal_a_failed_explanation_leaves_the_report_and_what_is_in_it_and_the_chat_goes_on(tmp_path):
    llm = ScriptedLLM(call("propose_request", request=request()), say("Proposed."), network_down, say("Here I am."))

    shown = _chat(["test my policy", approve_the_last, "are you there?", "quit"], llm, tmp_path)

    after = shown.split("Done. Report: ")[1]
    assert "The agent could not explain the report: network down" in after
    lines = after.splitlines()
    assert "- sensor-noise: pass" in lines and any(line.startswith("- sensor-offset: ") for line in lines)
    assert any(line.startswith("- stuck-joint: not run") for line in lines)
    assert shown.endswith("Here I am.")
    assert "R1 finished" in llm.calls[-1]["messages"][-1]["content"]  # not still being explained


def test_a_requester_given_with_a_gate_is_recorded():
    gate = ApprovalGate()
    session = ChatSession(ScriptedLLM(call("propose_request", request=request()), say("ok")), gate=gate, requester="sahar")

    assert json.loads(session.send("go").proposal.text)["metadata"]["requested_by"] == "sahar"


def test_approved_runs_from_two_terminal_sessions_get_separate_report_folders(tmp_path):
    def approve(shown):
        return "approve " + shown.split("To run it, type: approve ")[-1].split()[0]

    for scenarios in (["sensor-noise"], ["sensor-offset"]):
        reasons = {"metadata": {"reasons": {name: "r" for name in scenarios}}}
        llm = ScriptedLLM(call("propose_request", request=request(scenarios=scenarios, **reasons)), say("ok"))
        assert "Done. Report" in _chat(["go", approve, "quit"], llm, tmp_path)

    assert len(list((tmp_path / "runs").iterdir())) == 2


def test_the_llm_is_chosen_by_config_and_its_key_comes_only_from_the_secrets_file(monkeypatch):
    built = {}

    def scripted_backend(settings, api_key):
        built.update(settings=settings, api_key=api_key)
        return ScriptedLLM(say("hi"))

    monkeypatch.setitem(agent.LLM_BACKENDS, "scripted", scripted_backend)
    monkeypatch.setenv("LAB_LLM_KEY", "shell-value-not-used")
    config = {"backend": "scripted", "model": "some-other-model", "api_key_secret": "LAB_LLM_KEY"}

    with pytest.raises(ValueError, match="LAB_LLM_KEY"):
        agent.load_llm(config)  # set only in the shell: does not count
    secrets.set_secret("LAB_LLM_KEY", "lab-key-123456")
    llm = agent.load_llm(config)

    assert built == {"settings": config, "api_key": "lab-key-123456"}
    assert ChatSession(llm).send("hello").text == "hi"


@pytest.mark.parametrize("config, message", [
    ({"backend": "no-such-provider"}, "not available"),
    ({"backend": "anthropic", "api_key": "sk-in-the-config"}, "unknown fields"),
])
def test_a_bad_llm_config_is_rejected(config, message):
    with pytest.raises(ValueError, match=message):
        agent.load_llm(config)


def test_the_repository_config_names_a_secret_and_holds_no_key():
    config = json.loads(agent.DEFAULT_LLM_CONFIG.read_text())

    assert config["backend"] in agent.LLM_BACKENDS and config["api_key_secret"] == "ANTHROPIC_API_KEY"
    assert not any(isinstance(value, str) and value.startswith("sk-") for value in config.values())
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        agent.load_llm()  # no key set in this test's secrets file: nothing else is used


def test_the_anthropic_adapter_never_falls_back_to_credentials_on_the_machine():
    with pytest.raises(ValueError, match="api_key"):
        AnthropicLLM()


def test_the_terminal_chat_says_why_it_cannot_start_without_a_key(tmp_path):
    import importlib.util

    spec = importlib.util.spec_from_file_location("chat_script", ROOT / "scripts" / "chat.py")
    chat = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chat)
    shown = []

    assert chat.main(["--out", str(tmp_path)], read=lambda prompt: "quit", write=shown.append) == 1
    assert "ANTHROPIC_API_KEY" in shown[0] and "manage_secrets.py set" in shown[0]

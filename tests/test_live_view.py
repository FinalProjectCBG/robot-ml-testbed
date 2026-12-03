"""Ticket 39: watch each test live (the arm's trace per scenario) and a labelled scripted demo agent."""
import time

import pytest

from testbed.agent import ChatSession, load_llm
from testbed.chat_ui import ChatApp
from testbed.demo_agent import ScriptedDemoLLM
from test_chat_agent import ScriptedLLM, call, request, say  # noqa: F401


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


def finished(app, run_id, timeout=30):
    deadline = time.time() + timeout
    while app.run_status(run_id)["state"] not in ("done", "error") and time.time() < deadline:
        time.sleep(0.05)
    return app.run_status(run_id)


def run_once(tmp_path, **extra):
    script = (call("propose_request", request=request(**extra)), say("Approve to run."), say("Explained."))
    app = ChatApp(ScriptedLLM(*script), out_dir=tmp_path / "runs")
    proposal = app.message("Test it.")["proposal"]
    run_id = app.approve(proposal["id"], proposal["digest"])
    return app, run_id, finished(app, run_id)


def test_progress_events_name_each_scenarios_step_log(tmp_path):
    app, run_id, run = run_once(tmp_path)

    scenarios = [event for event in run["events"] if event["kind"] == "scenario"]
    assert [event["vulnerability"] for event in scenarios] == ["baseline", "sensor-noise", "sensor-offset"]
    assert all(event["step_log"].endswith("trace.jsonl") for event in scenarios)


def test_the_trace_of_an_arm_run_has_true_and_perceived_angles_and_the_unsafe_steps(tmp_path):
    app, run_id, run = run_once(tmp_path)
    offset = next(e for e in run["events"] if e.get("vulnerability") == "sensor-offset")

    trace = app.trace(run_id, offset["step_log"])

    assert trace["limits"] == [-2.6, 2.6] and len(trace["target"]) == 2
    steps = trace["steps"]
    assert len(steps) > 10 and all(len(step["q"]) == 2 for step in steps)
    assert any(step.get("seen") and step["seen"] != step["q"] for step in steps)  # the offset sensor lied
    assert any(step["unsafe"] for step in steps)  # and the arm went past its limit
    baseline = app.trace(run_id, run["events"][1]["step_log"])
    assert not any(step["unsafe"] for step in baseline["steps"])


def test_a_trace_outside_the_run_folder_or_of_an_unknown_run_is_refused(tmp_path):
    app, run_id, run = run_once(tmp_path)

    assert app.trace(run_id, "../../secrets/.env") is None
    assert app.trace("R99", "runs/00-baseline/trace.jsonl") is None


def test_a_trace_without_joint_data_has_no_steps(tmp_path):
    app, run_id, run = run_once(tmp_path)
    log = app.run_file(run_id, run["events"][1]["step_log"])
    log.write_text('{"step": 0, "phase": "plan", "plan": []}\n')

    trace = app.trace(run_id, run["events"][1]["step_log"])
    assert trace["steps"] == [] and trace["target"] is None  # no arm, so no arm target drawn


def test_the_scripted_demo_agent_proposes_runs_and_explains_from_the_real_report(tmp_path):
    llm = load_llm({"backend": "scripted-demo"})
    assert isinstance(llm, ScriptedDemoLLM) and llm.scripted
    app = ChatApp(llm, out_dir=tmp_path / "runs")

    turn = app.message("Test my arm controller against sensor and actuator faults.")

    assert [t["name"] for t in turn["tools"]] == ["list_model_types", "list_vulnerabilities", "propose_request"]
    proposal = turn["proposal"]
    assert proposal["summary"]["model_type"] == "control-policy" and len(proposal["would_run"]) >= 5
    run = finished(app, app.approve(proposal["id"], proposal["digest"]))
    assert run["state"] == "done"
    failed = [s["vulnerability"] for s in run["report"]["scenarios"] if s["outcome"] != "pass"]
    for name in failed:
        assert name in run["explanation"]
    assert str(run["report"]["resilience_index"])[:4] in run["explanation"]


def test_the_page_state_says_when_the_agent_is_scripted(tmp_path):
    scripted = ChatApp(ScriptedDemoLLM(), out_dir=tmp_path / "a")
    live = ChatApp(ScriptedLLM(), out_dir=tmp_path / "b")

    assert scripted.state()["agent"]["scripted"] is True
    assert "scripted" in scripted.state()["agent"]["label"].lower()
    assert live.state()["agent"]["scripted"] is False


def test_the_scripted_agent_answers_other_messages_without_proposing(tmp_path):
    session = ChatSession(ScriptedDemoLLM())
    session.send("Test my arm controller.")
    turn = session.send("What does sensor-offset do?")

    assert turn.proposal is None and turn.text

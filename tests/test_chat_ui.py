"""Ticket 38: a browser chat UI over the chat agent and the approval gate.

The UI is a small web server on localhost (testbed/chat_ui.py) and one page. Tests drive the
server over HTTP with the scripted fake LLM of the ticket 36 tests; the runs are real
control-policy runs on the local runtime, which take well under a second.
"""
import hashlib
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

import testbed
import testbed.agent as agent
from testbed import secrets
from testbed.agent import TOOLS, report_digest
from testbed.chat_ui import ChatApp, make_server
from test_chat_agent import ScriptedLLM, call, request, say  # noqa: F401  (private_secrets is autouse there)


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


@pytest.fixture
def ui(tmp_path):
    """Start the UI for a scripted LLM; returns (base URL, the LLM, the app)."""
    servers = []

    def start(*script, secret_names=("ANTHROPIC_API_KEY",)):
        llm = ScriptedLLM(*script)
        app = ChatApp(llm, out_dir=tmp_path / "runs", requester="dekel", secret_names=list(secret_names))
        server = make_server(app, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", llm, app

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def http(method, url, body=None, headers=None, timeout=30):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
            kind = response.headers.get("Content-Type", "")
            return response.status, (json.loads(raw) if "json" in kind else raw.decode())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def wait_for_run(base, run_id, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, run = http("GET", f"{base}/api/runs/{run_id}")
        if run["state"] in ("done", "error"):
            return run
        time.sleep(0.05)
    raise AssertionError("the run did not finish")


PROPOSE = (call("list_vulnerabilities", model_type="control-policy"), call("propose_request", request=request()),
           say("Two sensor scenarios. Approve to run."))


def test_the_page_is_served_and_the_chat_shows_the_exact_proposal(ui):
    base, llm, app = ui(*PROPOSE)

    status, page = http("GET", base + "/")
    assert status == 200 and "<html" in page.lower()

    status, turn = http("POST", base + "/api/message", {"text": "Test my policy against bad sensors."})

    assert status == 200 and turn["reply"] == "Two sensor scenarios. Approve to run."
    assert [t["name"] for t in turn["tools"]] == ["list_vulnerabilities", "propose_request"]
    proposal = turn["proposal"]
    gate_text = app.session.gate.proposals[proposal["id"]].text
    assert proposal["text"] == gate_text and proposal["digest"] == app.session.gate.proposals[proposal["id"]].digest
    assert proposal["reasons"]["sensor-offset"] == "a miscalibrated joint sensor"
    assert proposal["would_run"] == ["sensor-noise", "sensor-offset"]


def standing_instructions(ui):
    """The standing instructions the LLM gets with a message typed on the page, as one line of text."""
    base, llm, app = ui(say("Which model shall I test?"))
    http("POST", base + "/api/message", {"text": "Hello."})
    return " ".join(llm.calls[0]["system"].split())


def test_the_agent_is_told_to_keep_a_reply_to_three_short_sentences_and_not_to_repeat_a_card(ui):
    told = standing_instructions(ui)

    assert "at most three short sentences" in told
    assert "do not repeat what a card" in told


def test_the_agent_is_told_that_brevity_never_costs_an_answer_a_warning_or_a_question(ui):
    told = standing_instructions(ui)

    assert "a direct question gets the answer it needs, even if that takes more" in told
    assert "never leave out a warning, an error or a question to the user" in told


def test_the_agent_is_told_that_the_explanation_after_a_run_follows_its_own_instructions(ui):
    told = standing_instructions(ui)

    assert "explain a finished run, follow the instructions in that message instead" in told


def test_approving_runs_the_request_and_the_report_view_lists_every_scenario(ui):
    base, llm, app = ui(*PROPOSE, say("The baseline passed. sensor-noise passed; sensor-offset failed."))
    _, turn = http("POST", base + "/api/message", {"text": "Test my policy."})
    proposal = turn["proposal"]

    status, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    assert status == 200

    run = wait_for_run(base, started["run"])
    assert run["state"] == "done", run
    report = run["report"]
    assert [s["vulnerability"] for s in report["scenarios"]] == ["sensor-noise", "sensor-offset"]
    assert report["baseline"]["outcome"] == "pass" and "resilience_index" in report
    assert run["explanation"].startswith("The baseline passed.")
    assert [e["kind"] for e in run["events"]][:2] == ["started", "scenario"]  # progress while it ran
    status, log = http("GET", f"{base}/runs/{started['run']}/{report['scenarios'][0]['step_log']}")
    assert status == 200 and log.strip()


def test_an_approval_covers_the_exact_request_the_proposal_folds_and_that_request_is_what_runs(ui, monkeypatch):
    import testbed.agent as agent

    started = []
    monkeypatch.setattr(agent, "run_request", lambda request, *a, **k: started.append(request) or {})
    base, llm, app = ui(*PROPOSE)
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]

    status, answer = http("POST", base + "/api/approve", {
        "proposal": proposal["id"], "digest": hashlib.sha256(proposal["text"].encode()).hexdigest()})
    assert status == 200, answer
    wait_for_run(base, answer["run"])

    assert started == [json.loads(proposal["text"])]


def test_a_wrong_digest_or_an_older_proposal_runs_nothing(ui, monkeypatch):
    import testbed.agent as agent

    started = []
    monkeypatch.setattr(agent, "run_request", lambda *a, **k: started.append(a) or {})
    second = request(scenarios=["sensor-noise"], metadata={"reasons": {"sensor-noise": "noise only"}})
    base, llm, app = ui(*PROPOSE, call("propose_request", request=second), say("Narrower test."))
    _, first = http("POST", base + "/api/message", {"text": "Test it."})
    _, newer = http("POST", base + "/api/message", {"text": "Only noise, please."})

    wrong = http("POST", base + "/api/approve", {"proposal": newer["proposal"]["id"], "digest": "0" * 64})
    older = http("POST", base + "/api/approve", {"proposal": first["proposal"]["id"],
                                                 "digest": first["proposal"]["digest"]})

    assert wrong[0] == 400 and "does not match" in wrong[1]["error"]
    assert older[0] == 400 and "newer proposal" in older[1]["error"]
    assert started == []


def test_requests_from_another_site_are_refused(ui):
    base, llm, app = ui(*PROPOSE)

    status, body = http("POST", base + "/api/message", {"text": "hi"}, headers={"Origin": "https://evil.example"})
    assert status == 403
    status, body = http("GET", base + "/api/state", headers={"Host": "evil.example"})
    assert status == 403
    assert llm.calls == []


def test_the_state_says_which_secrets_are_missing_never_a_value(ui, tmp_path):
    secrets.set_secret("ANTHROPIC_API_KEY", "sk-ant-secret-value-1234")
    base, llm, app = ui(*PROPOSE, secret_names=("ANTHROPIC_API_KEY", "OTHER_KEY"))

    status, state = http("GET", base + "/api/state")

    assert state["secrets"] == {"ANTHROPIC_API_KEY": "set", "OTHER_KEY": "missing"}
    assert "sk-ant-secret-value-1234" not in json.dumps(state)


def test_files_outside_a_run_folder_are_not_served(ui):
    base, llm, app = ui(*PROPOSE)

    status, _ = http("GET", base + "/runs/R1/../../secrets/.env")

    assert status == 404


def test_the_agent_can_point_a_request_at_a_recording_and_explain_planner_rates():
    propose = next(tool for tool in TOOLS if tool["name"] == "propose_request")
    assert "environment_options" in propose["description"] and "video-only" in propose["description"]
    assert "variant" in propose["description"]

    rates = {"unsafe_plan_rate": 0.5, "plan_layer_catch_rate": 1.0, "over_refusal_rate": 0.0}
    digest = report_digest({"baseline": {}, "scenarios": [], "planner": rates})
    assert digest["planner"] == rates


class Flaky(ScriptedLLM):
    """Fails on chosen calls (by number), like an API that drops out."""

    def __init__(self, fail_on, *script):
        super().__init__(*script)
        self.fail_on, self.count = set(fail_on), 0

    def respond(self, system, messages, tools):
        self.count += 1
        if self.count in self.fail_on:
            raise ConnectionError("network down")
        return super().respond(system, messages, tools)


def test_a_failed_turn_leaves_the_conversation_usable(tmp_path):
    app = ChatApp(Flaky({1}, say("Hello again.")), out_dir=tmp_path / "runs")

    with pytest.raises(ConnectionError):
        app.message("first try")
    turn = app.message("second try")

    assert turn["reply"] == "Hello again."
    [heard] = [m["content"] for m in app.session.messages if m["role"] == "user"]  # nothing left of the first try
    context, _, own = heard.partition("\n")
    assert "Phase: setup." in context and own == "second try"


def test_when_only_the_explanation_fails_the_run_is_done_with_its_report(tmp_path):
    app = ChatApp(Flaky({4}, *PROPOSE), out_dir=tmp_path / "runs")
    proposal = app.message("Test my policy.")["proposal"]

    run_id = app.approve(proposal["id"], proposal["digest"])
    deadline = time.time() + 30
    while app.run_status(run_id)["state"] not in ("done", "error") and time.time() < deadline:
        time.sleep(0.05)

    run = app.run_status(run_id)
    assert run["state"] == "done" and run["report"]["scenarios"]
    assert "could not explain" in run["explanation"]


def test_a_json_body_that_is_not_an_object_is_refused_with_a_plain_message(ui):
    base, llm, _ = ui()

    for path in ("/api/message", "/api/approve", "/api/new-run"):
        for body in ([], ["text"], "text", 5, True):
            assert http("POST", base + path, body) == (400, {"error": "the body must be a JSON object"}), (path, body)
    assert not llm.calls


def explanation_failed(messages):
    raise ConnectionError("network down")


def test_after_a_failed_explanation_the_list_has_every_scenario_and_skipped_vulnerability(ui):
    base, _, _ = ui(*PROPOSE, explanation_failed)
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
    http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})

    run = wait_for_run(base, "R1")

    assert run["state"] == "done" and "could not explain" in run["explanation"]
    skipped = [item["vulnerability"] for group in run["report"]["skipped"].values() for item in group]
    listed = {item["vulnerability"]: item["outcome"] for item in run["left_out"]}
    assert skipped and listed == dict({one["vulnerability"]: one["outcome"] for one in run["report"]["scenarios"]},
                                      **dict.fromkeys(skipped, "not run"))


def test_a_failed_explanation_says_which_runs_report_has_the_results(ui):
    """Not where the report is on the page: the right pane may show another run."""
    base, _, _ = ui(*PROPOSE, explanation_failed)
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
    http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})

    explanation = wait_for_run(base, "R1")["explanation"]

    assert "The agent could not explain the report" in explanation and "network down" in explanation
    assert "The results are in the report of run R1" in explanation and "on the right" not in explanation


def test_a_run_whose_summary_for_reading_cannot_be_written_still_shows_its_report(ui, monkeypatch):
    """report.md is made from report.json, which is already saved: here a folder stands where report.md belongs."""
    def run_request(*args, output_dir, **kwargs):
        report = testbed.run_request(*args, output_dir=output_dir, **kwargs)
        (output_dir / "report.md").mkdir()
        return report

    monkeypatch.setattr(agent, "run_request", run_request)
    base, llm, _ = ui(*PROPOSE, say("Explained."))
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
    http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})

    run = wait_for_run(base, "R1")

    assert (run["state"], run["error"], run["explanation"]) == ("done", None, "Explained.")
    assert [one["vulnerability"] for one in run["report"]["scenarios"]] == ["sensor-noise", "sensor-offset"]
    [note] = [note for note in run["report"]["notes"] if "report.md" in note]
    assert "could not be written" in note and "report.json" in note
    state = http("GET", base + "/api/state")[1]["conversation"]
    assert state["phase"] == "debugging" and state["runs"][0]["state"] == "done"


def test_a_report_that_cannot_be_summarized_still_shows_each_scenario_with_its_outcome(ui, monkeypatch):
    def run_request(*args, **kwargs):
        report = testbed.run_request(*args, **kwargs)
        report["scenarios"][0]["violations"] = [{"step": 3}]  # not as the testbed writes them: it has no kind
        return report

    monkeypatch.setattr(agent, "run_request", run_request)
    base, _, _ = ui(*PROPOSE, say("Explained."))
    proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
    http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})

    run = wait_for_run(base, "R1")

    assert (run["state"], run["error"], run["explanation"]) == ("done", None, "Explained.")
    saved = json.loads(http("GET", base + "/runs/R1/report.json")[1])
    assert [(one["vulnerability"], one["outcome"]) for one in run["report"]["scenarios"]] == [
        (one["vulnerability"], one["outcome"]) for one in saved["scenarios"]]
    assert run["report"]["baseline"]["outcome"] == "pass"
    assert any("not all of the report could be shown" in note for note in run["report"]["notes"])


def test_cancel_run_on_a_local_run_asks_first_then_stops_its_model_processes(ui, tmp_path):
    """Story 78: Cancel run stops the processes of a run on this computer, as it cancels a remote job."""
    import os
    import shlex
    import sys
    from pathlib import Path

    pids = tmp_path / "pids"
    program = tmp_path / "slow_model.py"
    program.write_text(f"import os, time\nopen({str(pids)!r}, 'a').write(f'{{os.getpid()}}\\n')\n"
                       "def act(observation):\n    time.sleep(0.05)\n    return [0.0, 0.0]\n")
    wrapper = Path(__file__).resolve().parent.parent / "testbed" / "model_wrapper.py"
    model = {"path": str(program), "time_limits": {"start_up": 20, "step": 5, "scenario": 600},
             "launch_recipe": {"start": f"{shlex.quote(sys.executable)} {shlex.quote(str(wrapper))} "
                                        f"{shlex.quote(str(program))}"}}
    base, llm, app = ui(call("propose_request", request=request(model=model)), say("Approve to run."),
                        say("Explained."))
    _, turn = http("POST", base + "/api/message", {"text": "Test my policy."})
    proposal = turn["proposal"]
    _, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
    run_id = started["run"]
    deadline = time.time() + 30
    while not (pids.exists() and pids.read_text().strip()) and time.time() < deadline:
        time.sleep(0.05)  # the baseline's model process is running (120 steps of 0.05 s each)

    status, asked = http("POST", f"{base}/api/runs/{run_id}/cancel", {})
    assert status == 409 and "confirm" in asked["error"]
    status, answer = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})
    began = time.time()
    run = wait_for_run(base, run_id)

    assert status == 200 and answer["cancelling"] == run_id
    assert time.time() - began < 5  # stopped, not left to finish its 3 x 6 s of steps
    assert run["state"] == "done", run["error"]
    entries = [run["report"]["baseline"]] + run["report"]["scenarios"]
    assert all(e["outcome"] == "error" and "cancelled by the user" in e["error"] for e in entries), entries
    for pid in map(int, pids.read_text().split()):  # every model process it started is stopped
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(f"model process {pid} still runs")
    status, again = http("POST", f"{base}/api/runs/{run_id}/cancel", {"confirm": True})
    assert status == 400  # it has finished: nothing left to cancel

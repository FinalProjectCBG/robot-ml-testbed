"""Ticket 38: a browser chat UI over the chat agent and the approval gate.

The UI is a small web server on localhost (testbed/chat_ui.py) and one page. Tests drive the
server over HTTP with the scripted fake LLM of the ticket 36 tests; the runs are real
control-policy runs on the local runtime, which take well under a second.
"""
import json
import threading
import time
import urllib.error
import urllib.request

import pytest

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


def http(method, url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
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


def test_the_page_shows_which_secrets_are_set_never_their_values(ui, tmp_path):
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
    assert [m["content"] for m in app.session.messages if m["role"] == "user"] == ["second try"]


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

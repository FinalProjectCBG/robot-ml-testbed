"""The approved chat's identity, through the local HTTP API and the resulting reports."""
import json
import shlex
import shutil
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from testbed import secrets
from testbed.agent import load_llm
from testbed.chat_ui import ChatApp, make_server
from test_agent_model import DEMO, MODEL, private, website  # noqa: F401
from test_chat_agent import ScriptedLLM, call, private_secrets, request, say  # noqa: F401
from test_chat_ui import http, wait_for_run
from test_claude_cli import result
from test_openai_compat import KEY, text, tool_call
from test_remote_runs import registry, remote, remote_model, run_folder  # noqa: F401
from test_remote_runs import request as remote_request
from test_suggested_fixes import process_request, program


@contextmanager
def serving(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def provider(tmp_path, answers):
    """An OpenAI-compatible provider that returns a scripted list of response envelopes."""
    secrets.set_secret("CHAT_KEY", KEY)

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(answers.pop(0)).encode())

    with serving(HTTPServer(("127.0.0.1", 0), Provider)) as url:
        config = tmp_path / "private-config" / "agent-llm.lab.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"backend": "openai-compatible", "model": "chosen",
                                      "api_key_secret": "CHAT_KEY", "options": {"base_url": url + "/private-api"}}))
        yield config


def approve(llm, tmp_path, **options):
    with serving(make_server(ChatApp(llm, tmp_path / "runs", **options), port=0)) as base:
        status, turn = http("POST", base + "/api/message", {"text": "Test my policy."})
        assert status == 200, turn
        proposal = turn["proposal"]
        status, started = http("POST", base + "/api/approve", {"proposal": proposal["id"], "digest": proposal["digest"]})
        assert status == 200, started
        run = wait_for_run(base, started["run"])
        assert run["state"] == "done", run
        root = f"{base}/runs/{started['run']}"
        report = json.loads(http("GET", root + "/report.json")[1])
        markdown = http("GET", root + "/report.md")[1]
        assert report["request"] == json.loads(proposal["text"])
        return report, markdown


def test_chat_records_the_loaded_configuration_even_when_the_provider_reports_no_model(tmp_path):
    answers = [{"choices": [tool_call("propose_request", {"request": request()})]},
               {"choices": [text("Approve to run.")]}, {"choices": [text("Explained.")]}]
    with provider(tmp_path, answers) as config:
        report, markdown = approve(load_llm(config), tmp_path)

    assert report["chat_agent"] == {"config": "agent-llm.lab.json", "backend": "openai-compatible",
                                    "model": "chosen", "responding_models": []}
    assert "chat_agent" not in report["request"]
    assert "chosen" not in str(report["model"])
    for private in (KEY, "private-config", "private-api"):
        assert private not in json.dumps(report) + markdown


def test_the_report_names_distinct_provider_models_through_approval_and_excludes_the_explanation(tmp_path):
    answers = [{"model": "provider/first", "choices": [tool_call("list_model_types", {})]},
               {"model": "provider/first", "choices": [tool_call("propose_request", {"request": request()})]},
               {"model": "fallback:v2", "choices": [text("Approve.")]},
               {"model": "explainer", "choices": [text("Explained.")]}]
    with provider(tmp_path, answers) as config:
        report, markdown = approve(load_llm(config), tmp_path)

    assert report["chat_agent"]["responding_models"] == ["provider/first", "fallback:v2"]
    assert "explainer" not in json.dumps(report) + markdown
    assert "Chat agent" in markdown
    for name in ("agent-llm.lab.json", "openai-compatible", "chosen", "provider/first", "fallback:v2"):
        assert name in markdown


def test_approval_records_the_selected_model_id_even_with_a_different_next_agent(tmp_path, private):
    model = "team/research@v2"
    replies = [{"model": model, "choices": [tool_call("propose_request", {"request": request()})]},
               {"model": model, "choices": [text("Approve.")]}, {"choices": [text("Explained.")]}]
    with provider(tmp_path, replies) as config:
        shutil.copy(config, private)
        choice = {"config": "private:" + config.name, "model": model}
        with website(private) as base:
            assert http("PUT", base + MODEL, choice)[0] == 200
            assert http("POST", base + "/api/new-run", {})[0] == 200
            proposal = http("POST", base + "/api/message", {"text": "Test my policy."})[1]["proposal"]
            status, state = http("PUT", base + MODEL, {"config": DEMO})
            assert status == 200 and state["current"]["model"] == model and state["next"]["config"] == DEMO
            approval = {"proposal": proposal["id"], "digest": proposal["digest"]}
            status, started = http("POST", base + "/api/approve", approval)
            assert status == 200 and wait_for_run(base, started["run"])["state"] == "done"
            report = json.loads(http("GET", f"{base}/runs/{started['run']}/report.json")[1])

    assert report["chat_agent"] == {"config": config.name, "backend": "openai-compatible",
                                    "model": model, "responding_models": [model]}


def test_private_paths_urls_secrets_and_markup_in_model_ids_never_become_attribution(tmp_path):
    answers = [{"model": value, "choices": [tool_call("list_model_types", {}, call_id=f"c{i}")]}
               for i, value in enumerate((f"echoed-{KEY}", "/users/lab/private-folder", "../private-folder",
                                          "https://user:password@example.test", "a`\n# counterfeit"))]
    answers += [{"model": "real", "choices": [tool_call("propose_request", {"request": request()})]},
                {"choices": [text("Approve.")]}, {"choices": [text("Explained.")]}]
    with provider(tmp_path, answers) as config:
        settings = dict(json.loads(config.read_text()), model="/users/lab/private-weights")
        llm = load_llm(settings, config_name=config)
        secrets.unset_secret("CHAT_KEY")  # a long-lived conversation can outlast a key
        report, markdown = approve(llm, tmp_path)

    assert report["chat_agent"] == {"config": config.name, "backend": "openai-compatible",
                                    "model": None, "responding_models": ["real"]}
    for private in (KEY, "private-folder", "password", "counterfeit", "private-weights", "private-config"):
        assert private not in json.dumps(report) + markdown


def test_remote_run_preserves_the_real_identity_only_in_finished_reports_and_rejects_a_forged_one(remote, tmp_path):
    output = tmp_path / "remote-runs"
    proposed = remote_request(remote_model(output), scenarios=["sensor-offset"],
                              metadata={"reasons": {"sensor-offset": "calibration"}, "chat_agent": {"model": "forged"}})
    answers = [{"model": "actual-remote-chat", "choices": [tool_call("propose_request", {"request": proposed})]},
               {"choices": [text("Approve.")]}, {"choices": [text("Explained.")]}]
    with provider(tmp_path, answers) as config:
        report, markdown = approve(load_llm(config), tmp_path, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    folder = run_folder(output)
    copy = json.loads((folder / "report.json").read_text())
    expected = {"config": config.name, "backend": "openai-compatible", "model": "chosen",
                "responding_models": ["actual-remote-chat"]}
    assert report["chat_agent"] == copy["chat_agent"] == expected
    assert "actual-remote-chat" in markdown
    job = (folder / "job.json").read_text() + (folder / "job.sh").read_text()
    for field in ("chat_agent", config.name, "actual-remote-chat", "chosen"):
        assert field not in job
    for private in ("forged", KEY, "CHAT_KEY", "private-config", "private-api"):
        assert private not in json.dumps([copy, report]) + markdown + job


def test_anthropic_fallback_and_default_are_identified_from_the_sdk_response_and_loaded_client(tmp_path, monkeypatch):
    answers = [dict(call("propose_request", request=request()), model="claude-primary"),
               dict(say("Approve."), model="claude-fallback"), say("Explained.")]

    def create(**kwargs):
        return SimpleNamespace(to_dict=lambda: answers.pop(0))

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    sdk = SimpleNamespace(Anthropic=lambda **kwargs: client, DefaultHttpxClient=SimpleNamespace)
    monkeypatch.setitem(sys.modules, "anthropic", sdk)
    secrets.set_secret("CHAT_KEY", KEY)
    llm = load_llm({"backend": "anthropic", "api_key_secret": "CHAT_KEY"}, config_name="lab.json")
    report, markdown = approve(llm, tmp_path)
    assert report["chat_agent"] == {"config": "lab.json", "backend": "anthropic", "model": "claude-opus-5-5",
                                    "responding_models": ["claude-primary", "claude-fallback"]}
    assert "claude-fallback" in markdown


def test_claude_cli_model_usage_and_response_model_identify_the_models_behind_an_alias(tmp_path):
    tool = json.dumps({"name": "propose_request", "arguments": {"request": request()}})
    first = result(f"<tool_call>{tool}</tool_call>", modelUsage={"haiku-version": {"costUSD": 0}})
    second = result("Ready.", model="haiku-newer")
    cli = tmp_path / "private-cli"
    cli.write_text("#!/bin/sh\nif grep -q '<tool_result'; then\n"
                   f"echo {shlex.quote(second)}\nelse\necho {shlex.quote(first)}\nfi\n")
    cli.chmod(0o755)
    llm = load_llm({"backend": "claude-cli", "options": {"executable": str(cli)}}, config_name="cli.json")
    report, markdown = approve(llm, tmp_path)

    assert report["chat_agent"] == {"config": "cli.json", "backend": "claude-cli", "model": "haiku",
                                    "responding_models": ["haiku-version", "haiku-newer"]}
    assert "private-cli" not in json.dumps(report) + markdown


def test_an_injected_responder_cannot_supply_its_own_configuration_or_leak_it_into_reports(tmp_path):
    llm = ScriptedLLM(call("propose_request", request=request()), say("Approve."), say("Explained."))
    llm.chat_agent = {"config": "arbitrary", "api_key": KEY}
    report, markdown = approve(llm, tmp_path)

    assert "chat_agent" not in report
    assert "Chat agent" not in markdown and KEY not in json.dumps(report) + markdown


def test_approval_pins_the_identity_even_when_a_different_model_answers_during_the_run(tmp_path):
    release = tmp_path / "go"
    policy = program(tmp_path, "def act(observation): return [0.0, 0.0]", "policy.py")
    held = process_request(policy, setup=[f"while [ ! -f {shlex.quote(str(release))} ]; do sleep 0.05; done"])
    answers = [{"model": "author", "choices": [tool_call("propose_request", {"request": held})]},
               {"choices": [text("Approve.")]},
               {"model": "before-approval", "choices": [text("It tests calibration.")]},
               {"model": "during-run", "choices": [text("Still running.")]},
               {"model": "explainer", "choices": [text("Explained.")]}]
    with provider(tmp_path, answers) as config:
        app = ChatApp(load_llm(config), tmp_path / "runs")
        with serving(make_server(app, port=0)) as base:
            status, turn = http("POST", base + "/api/message", {"text": "Test this model."})
            assert status == 200, turn
            proposal = turn["proposal"]
            assert http("POST", base + "/api/message", {"text": "What does it test?"})[0] == 200
            status, started = http("POST", base + "/api/approve",
                                   {"proposal": proposal["id"], "digest": proposal["digest"]})
            assert status == 200, started
            try:
                status, answer = http("POST", base + "/api/message", {"text": "How is the run going?"})
                assert status == 200 and answer["reply"] == "Still running."
            finally:
                release.touch()
            run = wait_for_run(base, started["run"])
            assert run["state"] == "done", run
            saved = json.loads(http("GET", f"{base}/runs/{started['run']}/report.json")[1])
    assert saved["chat_agent"]["responding_models"] == ["author", "before-approval"]
    assert run["report"]["chat_agent"] == saved["chat_agent"]


def test_a_scripted_demo_is_labelled_as_such_and_the_same_request_outside_chat_has_no_agent(tmp_path):
    from testbed import run_request
    from testbed.render import render_report

    report, markdown = approve(load_llm("config/agent-llm.scripted-demo.json"), tmp_path)
    assert report["chat_agent"] == {"config": "agent-llm.scripted-demo.json", "backend": "scripted-demo",
                                    "model": None, "responding_models": []}
    assert "scripted demo" in markdown.lower() and "chosen model" not in markdown.lower()

    repeated = run_request(report["request"])
    assert "chat_agent" not in repeated
    assert "Chat agent" not in render_report(repeated)

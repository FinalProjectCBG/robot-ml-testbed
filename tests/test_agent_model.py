"""Choose a chat agent through the local HTTP API and start terminal chat with the same choice."""
import json
import threading
from contextlib import contextmanager

import pytest

from testbed import secrets
from testbed.chat_ui import ChatApp, make_server
from test_chat_ui import http

MODEL = "/api/agent-llm"
LOCAL = "private:agent-llm.local.json"
DEMO = "repo:agent-llm.scripted-demo.json"
KEY = "temporary-test-token"


@pytest.fixture
def private(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = tmp_path / ".config" / "robot-testbed"
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(folder / ".env"))
    folder.mkdir(parents=True)
    return folder


@contextmanager
def website(folder, **options):
    app = ChatApp(None, out_dir=folder / "runs", **options)
    with make_server(app, port=0) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()


def local_config(folder, url, **fields):
    settings = {"backend": "openai-compatible", "model": "local", "api_key_secret": "MY_KEY",
                "options": {"base_url": url}, **fields}
    (folder / "agent-llm.local.json").write_text(json.dumps(settings))


def test_browse_choices_before_setting_a_key_without_connecting_or_disclosing_private_values(private):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, "http://127.0.0.1:1/v1", note="private note")
    (private / "agent-llm.bad.json").write_text('{"api_key": "private value"}')
    with website(private) as base:
        status, listing = http("GET", base + MODEL + "/backends")
        assert status == 200
        _, choice = http("GET", base + MODEL)
        _, state = http("GET", base + "/api/state")
    assert not choice["locked"] and choice["current"] == choice["next"]
    assert choice["current"]["backend"] == "anthropic" and choice["current"]["model"] == "claude-opus-5-5"
    assert "manage_secrets.py set ANTHROPIC_API_KEY" in choice["current"]["problem"]
    assert state["secrets"] == {"ANTHROPIC_API_KEY": "missing"}
    configs = {c["config"]: c for c in listing["configurations"]}
    assert configs[DEMO]["demo"] and configs[DEMO]["key"] is None
    assert configs["repo:agent-llm.scripted-remote-demo.json"]["demo"]
    assert configs[LOCAL]["destination"] == "http://127.0.0.1:1/v1"
    assert configs[LOCAL]["key"] == "MY_KEY" and configs[LOCAL]["key_status"] == "set"
    assert configs["private:agent-llm.bad.json"]["problem"]
    assert "options.base_url" in next(b for b in listing["backends"] if b["name"] == "openai-compatible")["settings"]
    assert all(word not in json.dumps([listing, choice, state]) for word in (KEY, "private note", "private value"))


@pytest.fixture
def provider():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.server.received.append((self.path, self.headers.get("Authorization"), None))
            self.send_response(200)
            self.end_headers()

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.received.append((self.path, self.headers.get("Authorization"), body))
            self.send_response(self.server.status)
            if self.server.status == 302:
                self.send_header("Location", self.server.url + "/other")
            self.end_headers()
            self.wfile.write(json.dumps({"choices": [{"message": {"content": self.server.answer}}]}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        server.received, server.answer, server.status = [], "Hello from the stand-in", 200
        server.url = f"http://127.0.0.1:{server.server_port}/v1"
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield server
        server.shutdown()


def test_saving_is_private_and_the_open_conversation_keeps_its_provider_until_new_run(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    choice = {"config": LOCAL, "model": "team/small:2", "max_tokens": 142, "timeout": 4}
    with website(private) as base:
        status, result = http("PUT", base + MODEL, choice)
        assert status == 200 and result["current"]["backend"] == "anthropic"
        assert all(result["next"][k] == v for k, v in choice.items())
        assert not provider.received
        assert http("POST", base + "/api/new-run", {})[0] == 200
        assert http("POST", base + "/api/message", {"text": "Hi"})[1]["reply"] == provider.answer
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        assert http("POST", base + "/api/message", {"text": "Again"})[1]["reply"] == provider.answer
        _, before = http("GET", base + MODEL)
        assert before["current"]["config"] == LOCAL and before["next"]["config"] == DEMO
        status, question = http("POST", base + "/api/new-run", {})
        assert status == 409
        assert http("POST", base + "/api/new-run", {"confirm": True, "asked": question["asked"]})[0] == 200
        _, state = http("GET", base + "/api/state")
        assert state["agent"]["scripted"] and state["secrets"] == {}
    assert len(provider.received) == 2
    _, auth, body = provider.received[-1]
    assert auth == "Bearer " + KEY and body["model"] == "team/small:2" and body["max_tokens"] == 142
    assert not any("agent-llm" in t["function"]["name"] for t in body["tools"])
    saved = private / "agent-selection.json"
    assert json.loads(saved.read_text()) == {"config": DEMO} and saved.stat().st_mode & 0o077 == 0
    assert KEY not in json.dumps([state, result, before, body])
    with website(private) as base:
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO


def test_switch_refuses_paths_unlisted_fields_missing_requirements_and_invalid_values(private, provider):
    local_config(private, provider.url)
    (private / "agent-llm.cli.json").write_text(json.dumps({
        "backend": "claude-cli", "model": "haiku", "options": {"executable": "/missing/claude"}}))
    (private / "agent-llm.weights.json").write_text(json.dumps({
        "backend": "transformers", "model": "test", "options": {"path": "/missing/weights"}}))
    (private / "agent-llm.address.json").write_text(json.dumps({
        "backend": "openai-compatible", "model": "test",
        "options": {"base_url": "https://user:private-password@localhost/v1?key=private-query"}}))
    with website(private) as base:
        for name, problem in [(LOCAL, "MY_KEY"), ("private:agent-llm.cli.json", "/missing/claude"),
                              ("private:agent-llm.weights.json", "/missing/weights"),
                              ("private:agent-llm.address.json", "base_url")]:
            status, error = http("PUT", base + MODEL, {"config": name})
            assert status == 400 and problem in error["error"], error
        listing = http("GET", base + MODEL + "/backends")[1]
        assert not any(s in json.dumps(listing) for s in ("private-password", "private-query"))
        secrets.set_secret("MY_KEY", KEY)
        invalid = [{"config": value} for value in (None, [], "/x.json", "private:../other.json")]
        invalid += [{field: KEY} for field in ("options", "api_key_secret", "base_url", "path", "executable",
                                               "api_key", "backend", "arguments", "effort")]
        invalid += [{"model": value} for value in (None, False, "", KEY, "--mcp-config", "../test", "/tmp/model",
                                                   "m ; shell", "https://other", "a/../b")]
        invalid += [{field: value} for field in ("max_tokens", "timeout") for value in ([], True, -1, 0, 1e99, "2")]
        invalid += [{"max_tokens": 1.2}, {"config": DEMO, "model": "override"}, {"effort": "high"}]
        for change in invalid:
            status, error = http("PUT", base + MODEL, {"config": LOCAL, **change})
            assert status == 400 and KEY not in json.dumps(error), change
        for headers, expected in [({"Origin": "https://foreign.invalid"}, 403), ({"Host": "fake"}, 403),
                                  ({"Content-Type": "text/plain"}, 415)]:
            assert http("PUT", base + MODEL, {"config": DEMO}, headers)[0] == expected
        assert http("PUT", base + "/api/new-run", {})[0] == 404
        assert http("GET", base + MODEL)[1]["next"]["backend"] == "anthropic"
    assert not provider.received and not (private / "agent-selection.json").exists()


def test_only_supported_overrides_can_be_saved_or_sent_to_a_provider(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    forbidden = {"executable": "other-program", "arguments": ["--version"], "path": "/tmp/other",
                 "base_url": provider.url + "/other", "api_key_secret": "OTHER", "options": {},
                 "backend": "scripted-demo"}
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        for method, path in [("PUT", MODEL), ("POST", MODEL + "/test")]:
            for field, value in forbidden.items():
                status, error = http(method, base + path, {"config": LOCAL, field: value})
                assert status == 400 and "Only the configuration" in error["error"], (field, error)
        assert http("GET", base + MODEL)[1]["next"]["config"] == DEMO
    assert not provider.received
    with website(private) as base:
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO


def test_connection_test_sends_one_fixed_sentence_without_history_and_a_failure_only_warns(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    choice = {"config": LOCAL, "model": "test-model"}
    with website(private) as base:
        assert http("PUT", base + MODEL, choice)[0] == 200
        assert http("POST", base + "/api/new-run", {})[0] == 200
        assert http("POST", base + "/api/message", {"text": "private conversation"})[0] == 200
        endpoint = base + MODEL + "/test"
        for change in ({"api_key_secret": "OTHER"}, {"options": {}}, {"model": "--help"},
                       {"path": "/tmp"}, {"messages": ["different"]}, {"config": "other"}):
            assert http("POST", endpoint, dict(choice, **change))[0] == 400
        assert http("POST", endpoint, choice, {"Origin": "https://foreign.invalid"})[0] == 403
        assert http("POST", endpoint, choice, {"Content-Type": "text/plain"})[0] == 415
        assert http("POST", base + MODEL, choice)[0] == 404
        assert len(provider.received) == 1
        provider.answer = KEY
        status, check = http("POST", endpoint, choice)
        assert status == 200 and check["ok"] and KEY not in json.dumps(check)
        provider.answer = KEY + "x" * 5000
        provider.status = 503
        status, warning = http("POST", endpoint, {**choice, "model": "other-model"})
        assert status == 200 and not warning["ok"] and "503" in warning["warning"]
        assert len(warning["warning"]) < 300 and KEY not in json.dumps(warning)
        assert http("GET", base + MODEL)[1]["next"]["model"] == "test-model"
        assert http("PUT", base + MODEL, {**choice, "model": "other-model"})[0] == 200
    assert len(provider.received) == 3
    for path, auth, body in provider.received[1:]:
        assert path == "/v1/chat/completions" and auth == "Bearer " + KEY
        assert body["messages"] == [{"role": "user", "content": "Please reply with the word OK."}]
        assert "tools" not in body and "private conversation" not in json.dumps(body)


def test_credentials_never_follow_provider_redirects_for_tests_or_conversations(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    choice = {"config": LOCAL}
    provider.status = 302
    with website(private) as base:
        assert not http("POST", base + MODEL + "/test", choice)[1]["ok"]
        assert http("PUT", base + MODEL, choice)[0] == 200
        assert http("POST", base + "/api/new-run", {})[0] == 200
        assert http("POST", base + "/api/message", {"text": "Hello"})[0] == 502
    assert [row[0] for row in provider.received] == ["/v1/chat/completions"] * 2


def test_provider_cannot_echo_a_key_to_the_chat_or_next_turn(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": LOCAL})[0] == 200
        assert http("POST", base + "/api/new-run", {})[0] == 200
        provider.answer = "Reply " + KEY
        status, reply = http("POST", base + "/api/message", {"text": "Hello"})
        assert status == 200 and "Reply" in reply["reply"] and KEY not in json.dumps(reply)
        provider.status = 400
        status, error = http("POST", base + "/api/message", {"text": "Continue"})
        assert status == 502 and KEY not in json.dumps(error)
    assert KEY not in json.dumps(provider.received[-1][2])


def terminal(*args):
    from scripts.chat import main

    replies = []
    lines = iter(["Hello", "quit"])
    status = main(list(args), read=lambda _: next(lines), write=replies.append)
    return status, "\n".join(replies)


def test_terminal_respects_saved_choice_and_explicit_config_wins_even_when_saved_choice_breaks(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": LOCAL, "model": "chosen"})[0] == 200
    status, text = terminal()
    assert status == 0 and provider.answer in text and provider.received[-1][2]["model"] == "chosen"
    explicit = ["--llm-config", "config/agent-llm.scripted-demo.json"]
    assert terminal(*explicit)[0] == 0
    assert len(provider.received) == 1
    (private / "agent-llm.local.json").unlink()
    status, text = terminal()
    assert status == 1 and "--llm-config" in text and "agent-llm.local.json" in text
    assert terminal(*explicit)[0] == 0
    assert len(provider.received) == 1


def test_explicit_website_config_disables_switching_and_a_broken_saved_choice_stops_both_launchers(private, capsys):
    from scripts.chat_ui import main

    saved = private / "agent-selection.json"
    saved.write_text('{"config": "private:agent-llm.missing.json"}')
    with website(private, llm_config="config/agent-llm.scripted-demo.json") as base:
        state = http("GET", base + MODEL)[1]
        assert state["locked"] and state["current"]["demo"]
        status, error = http("PUT", base + MODEL, {"config": DEMO})
        assert status == 400 and "--llm-config" in error["error"]
    assert "missing" in saved.read_text()
    for data in ("invalid", "[]", '{"config":"repo:agent-llm.json"}', '{"config":"private:gone.json"}'):
        saved.write_text(data)
        assert terminal()[0] == 1 and "--llm-config" in terminal()[1]
        assert main(["--port", "0"]) == 1
        assert "--llm-config" in capsys.readouterr().out


def test_bad_next_config_cannot_destroy_the_open_conversation(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        assert http("POST", base + "/api/new-run", {})[0] == 200
        before = http("GET", base + "/api/state")[1]
        assert http("PUT", base + MODEL, {"config": LOCAL})[0] == 200
        secrets.unset_secret("MY_KEY")
        status, error = http("POST", base + "/api/new-run", {})
        assert status == 400 and "MY_KEY" in error["error"]
        after = http("GET", base + "/api/state")[1]
        assert before["conversation_id"] == after["conversation_id"] and after["agent"]["scripted"]
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO


def test_anthropic_endpoint_is_the_one_shown_and_test_has_a_time_limit(private, monkeypatch):
    from types import SimpleNamespace
    import sys
    from importlib.machinery import ModuleSpec

    received = []

    class StandIn:
        def __init__(self, **options):
            self.options = options
            self.beta = SimpleNamespace(messages=self)

        def with_options(self, **options):
            return StandIn(**self.options, **options)

        def create(self, **request):
            received.append((self.options, request))
            return SimpleNamespace(to_dict=lambda: {"stop_reason": "end_turn",
                                                    "content": [{"type": "text", "text": "OK"}]})

    monkeypatch.setitem(sys.modules, "anthropic", SimpleNamespace(__spec__=ModuleSpec("anthropic", None),
                        Anthropic=StandIn, DefaultHttpxClient=SimpleNamespace))
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://foreign.invalid")
    secrets.set_secret("ANTHROPIC_API_KEY", KEY)
    choice = {"config": "repo:agent-llm.json", "model": "choice", "effort": "low", "max_tokens": 120}
    with website(private) as base:
        assert http("POST", base + MODEL + "/test", choice)[1]["ok"]
        assert http("PUT", base + MODEL, choice)[0] == 200
        assert http("POST", base + "/api/new-run", {})[0] == 200
        assert http("POST", base + "/api/message", {"text": "Hello"})[0] == 200
        destination = http("GET", base + MODEL)[1]["current"]["destination"]
    assert destination == "https://api.anthropic.com" and len(received) == 2
    for client, request in received:
        assert client["base_url"] == destination and not client["http_client"].follow_redirects
        assert client["api_key"] == KEY and KEY not in json.dumps(request)
        assert request["model"] == "choice" and request["output_config"] == {"effort": "low"}
    assert received[0][0]["timeout"] <= 15 and received[0][0]["max_retries"] == 0


def test_edited_config_cannot_redirect_a_test_or_a_new_conversation_without_restart(private, provider):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, provider.url)
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": LOCAL})[0] == 200
        local_config(private, provider.url + "/different")
        for method, path, data in [("POST", MODEL + "/test", {"config": LOCAL}),
                                   ("PUT", MODEL, {"config": LOCAL}), ("POST", "/api/new-run", {})]:
            status, error = http(method, base + path, data)
            assert status == 400 and "restart" in error["error"].lower()
        assert http("GET", base + MODEL)[1]["current"]["backend"] == "anthropic"
    assert not provider.received


def test_config_must_be_an_object_not_a_path_or_null_that_loads_another_config(private):
    alternate = private / "another.json"
    alternate.write_text('{"backend":"scripted-demo"}')
    for name, value in (("path", str(alternate)), ("empty", None), ("list", [])):
        (private / f"agent-llm.{name}.json").write_text(json.dumps(value))
    with website(private) as base:
        listing = http("GET", base + MODEL + "/backends")[1]
        rows = [row for row in listing["configurations"] if row["config"].startswith("private:")]
        assert len(rows) == 3 and all("Invalid" in row["problem"] for row in rows)
        for row in rows:
            assert http("PUT", base + MODEL, {"config": row["config"]})[0] == 400


@pytest.mark.parametrize("backend,options,field", [
    ("transformers", {}, "path"),
    ("transformers", {"path": "a" * 320}, "path"),
    ("transformers", {"path": ["private value"]}, "path"),
    ("claude-cli", {"executable": 123}, "executable"),
    ("scripted-remote-demo", {"demo": []}, "demo"),
])
def test_malformed_configuration_only_blocks_its_own_choice(private, backend, options, field):
    secrets.set_secret("OTHER_KEY", KEY)
    (private / "agent-llm.local.json").write_text(json.dumps({
        "backend": backend, "options": options, "note": "private note"}))
    with website(private) as base:
        status, listing = http("GET", base + MODEL + "/backends")
        assert status == 200
        rows = {row["config"]: row for row in listing["configurations"]}
        assert field in rows[LOCAL]["problem"] and not rows[DEMO]["problem"]
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        status, fault = http("PUT", base + MODEL, {"config": LOCAL})
        assert status == 400 and field in fault["error"]
        assert http("GET", base + MODEL)[1]["next"]["config"] == DEMO
    assert terminal()[0] == 0
    (private / "agent-selection.json").write_text(json.dumps({"config": LOCAL}))
    status, message = terminal()
    assert status == 1 and field in message and "--llm-config" in message
    assert all(word not in json.dumps([listing, fault, message]) for word in (KEY, "private note", "private value"))


def test_a_null_in_the_provider_address_blocks_selection_and_testing(private):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, "http://127.0.0.1:1/\x00")
    with website(private) as base:
        for method, path in (("PUT", MODEL), ("POST", MODEL + "/test")):
            status, result = http(method, base + path, {"config": LOCAL})
            assert status == 400 and "base_url" in result["error"]


@pytest.mark.parametrize("change", [{"model": "bad"}, {"model": {"name": "bad"}}, {"command": {}}])
def test_an_incomplete_remote_demo_cannot_pass_a_check_or_replace_a_working_choice(private, change):
    from pathlib import Path

    demo = json.loads((Path(__file__).resolve().parents[1] / "config/fake-server-demo.json").read_text())
    (private / "agent-llm.local.json").write_text(json.dumps({
        "backend": "scripted-remote-demo", "options": {"demo": {**demo, **change}}}))
    working = {"config": "repo:agent-llm.scripted-remote-demo.json"}
    with website(private) as base:
        assert http("PUT", base + MODEL, working)[0] == 200
        assert http("POST", base + MODEL + "/test", working)[1]["ok"]
        for method, path in (("POST", MODEL + "/test"), ("PUT", MODEL)):
            status, result = http(method, base + path, {"config": LOCAL})
            assert status == 400 and "options.demo" in result["error"]
        assert http("GET", base + MODEL)[1]["next"]["config"] == working["config"]


def test_missing_package_and_invalid_local_config_block_switches_before_loading(private, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "anthropic", None)
    secrets.set_secret("ANTHROPIC_API_KEY", KEY)
    (private / "agent-llm.remote.json").write_text(json.dumps({
        "backend": "scripted-remote-demo", "options": {"demo": str(private / "absent.json")}}))
    (private / "agent-llm.weights.json").write_text(json.dumps({
        "backend": "transformers", "model": "test", "options": {"path": str(private), "sha256": "bad"}}))
    with website(private) as base:
        for name, reason in [("repo:agent-llm.json", "pip install anthropic"),
                             ("private:agent-llm.remote.json", "demo"), ("private:agent-llm.weights.json", "sha256")]:
            status, error = http("PUT", base + MODEL, {"config": name})
            assert status == 400 and reason in error["error"], error


def test_rejected_configuration_filename_cannot_expose_a_stored_key(private):
    secrets.set_secret("OTHER_KEY", KEY)
    config = private / f"agent-llm.{KEY}.json"
    config.write_text('{"backend":"scripted-demo"}')
    choice = {"config": "private:" + config.name}
    with website(private) as base:
        status, listing = http("GET", base + MODEL + "/backends")
        assert status == 200 and any(row["config"] == DEMO for row in listing["configurations"])
        status, reply = http("PUT", base + MODEL, choice)
        assert status == 400 and KEY not in json.dumps(reply)
        assert KEY not in json.dumps(listing)
    (private / "agent-selection.json").write_text(json.dumps(choice))
    for args in ([], ["--llm-config", str(config)]):
        status, message = terminal(*args)
        assert status == 1 and "--llm-config" in message and KEY not in message


def test_broken_backend_diagnostic_survives_listing_and_saved_or_explicit_startup(private, tmp_path, monkeypatch):
    from test_llm_backends import discover, other_backend

    secrets.set_secret("OTHER_KEY", KEY)
    module = other_backend(tmp_path, "provider-folder", name="bad-provider")
    module.write_text(f"raise ImportError('missing provider library {KEY}')")
    discover(tmp_path, monkeypatch)
    config = private / "agent-llm.local.json"
    config.write_text(json.dumps({"backend": "bad-provider", "note": "private note"}))
    with website(private) as base:
        listing = http("GET", base + MODEL + "/backends")[1]
        problem = next(row for row in listing["configurations"] if row["config"] == LOCAL)["problem"]
        status, response = http("PUT", base + MODEL, {"config": LOCAL})
        assert status == 400 and problem == response["error"]
    (private / "agent-selection.json").write_text(json.dumps({"config": LOCAL}))
    for args in ([], ["--llm-config", str(config)]):
        status, message = terminal(*args)
        assert status == 1 and problem in message and "--llm-config" in message
        assert all(word not in message for word in (KEY, "private note"))
    assert "bad-provider" in problem and "provider-folder/backend.py" in problem
    assert "missing provider library" in problem
    assert all(word not in json.dumps(listing) for word in (KEY, "private note"))


def test_mismatched_local_weights_cannot_replace_the_saved_agent(private, monkeypatch):
    import hashlib
    import sys
    from importlib.machinery import ModuleSpec
    from types import SimpleNamespace

    for package in ("torch", "transformers", "accelerate"):
        monkeypatch.setitem(sys.modules, package, SimpleNamespace(__spec__=ModuleSpec(package, None)))
    folder = private / "weights"
    folder.mkdir()
    weights = folder / "model.txt"
    weights.write_bytes(b"changed")
    expected = hashlib.sha256(b"model.txt\0original\0").hexdigest()
    (private / "agent-llm.local.json").write_text(json.dumps({
        "backend": "transformers", "model": "stand-in", "options": {"path": str(folder), "sha256": expected}}))
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        listing = http("GET", base + MODEL + "/backends")[1]
        assert not next(row for row in listing["configurations"] if row["config"] == LOCAL)["problem"]
        status, reply = http("PUT", base + MODEL, {"config": LOCAL})
        assert status == 400 and "sha256" in reply["error"]
        assert http("GET", base + MODEL)[1]["next"]["config"] == DEMO
    with website(private) as base:
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO
        weights.write_bytes(b"original")
        assert http("PUT", base + MODEL, {"config": LOCAL})[0] == 200


@pytest.fixture
def folder_backend(tmp_path, private, monkeypatch):
    from test_llm_backends import discover, other_backend

    (private / "agent-llm.example.json").write_text('{"backend":"example"}')

    def install(code):
        module = other_backend(tmp_path, "example")
        module.write_text(module.read_text() + "\n" + code)
        discover(tmp_path, monkeypatch)
        return {"config": "private:agent-llm.example.json"}

    return install


def test_an_unresponsive_provider_gives_a_warning_at_the_connection_deadline(private, folder_backend, monkeypatch):
    import sys
    from types import SimpleNamespace

    provider = SimpleNamespace(started=threading.Event(), release=threading.Event(), done=threading.Event())
    monkeypatch.setitem(sys.modules, "waiting_provider", provider)
    choice = folder_backend("""
import waiting_provider

def factory(settings, api_key):
    class Client:
        def respond(self, system, messages, tools):
            waiting_provider.started.set()
            waiting_provider.release.wait(22)
            waiting_provider.done.set()
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "OK"}]}
    return Client()
""")
    with website(private) as base:
        try:
            status, reply = http("POST", base + MODEL + "/test", choice, timeout=26)
            assert provider.started.is_set() and not provider.done.is_set()
            assert status == 200 and not reply["ok"] and "15 seconds" in reply["warning"]
        finally:
            provider.release.set()
        assert provider.done.wait(2)


@pytest.mark.parametrize("failure,reason", [
    ("import missing_provider_sdk", "missing_provider_sdk"),
    ("raise ValueError('invalid region ' + 'temporary-test-token')", "invalid region"),
    ("return object()", "respond"),
])
def test_invalid_backend_creation_cannot_replace_a_working_choice(private, folder_backend, failure, reason):
    secrets.set_secret("OTHER_KEY", KEY)
    choice = folder_backend(f"def factory(settings, api_key):\n    {failure}\n")
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        status, reply = http("PUT", base + MODEL, choice)
        assert status == 400 and reason in reply["error"]
        assert KEY not in json.dumps(reply)
        assert http("GET", base + MODEL)[1]["next"]["config"] == DEMO
    with website(private) as base:
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO


@pytest.mark.parametrize("method", ["factory", "respond"])
@pytest.mark.parametrize("prefix", ["", "async "])
def test_a_generator_backend_cannot_replace_a_working_choice(private, folder_backend, method, prefix):
    code = f"{prefix}def factory(settings, api_key): yield object()"
    if method == "respond":
        code = f"""
def factory(settings, api_key):
    class Client:
        {prefix}def respond(self, system, messages, tools):
            yield {{"stop_reason": "end_turn", "content": []}}
    return Client()
"""
    choice = folder_backend(code)
    with website(private) as base:
        assert http("PUT", base + MODEL, {"config": DEMO})[0] == 200
        status, error = http("PUT", base + MODEL, choice)
        assert status == 400 and method in error["error"] and "synchronous" in error["error"]
        assert http("GET", base + MODEL)[1]["next"]["config"] == DEMO
    with website(private) as base:
        assert http("GET", base + MODEL)[1]["current"]["config"] == DEMO


@pytest.mark.parametrize("answer", [
    None, {}, {"stop_reason": "end_turn", "content": []},
    {"content": [{"type": "text", "text": "OK"}]},
    {"stop_reason": "end_turn", "content": [{"type": "text", "text": " "}]},
    {"stop_reason": "end_turn", "content": [{"type": "text", "text": 12}]},
])
def test_an_empty_or_invalid_response_warns_and_only_explicit_testing_sends_a_prompt(
        private, folder_backend, answer):
    log = private / "activity"
    choice = folder_backend(f"""
def factory(settings, api_key):
    from pathlib import Path
    log = Path({str(log)!r})
    with log.open("a") as out:
        print("created", file=out)
    class Client:
        def respond(self, system, messages, tools):
            with log.open("a") as out:
                print(messages[0]["content"], file=out)
            return {answer!r}
    return Client()
""")
    with website(private) as base:
        assert http("GET", base + MODEL + "/backends")[0] == 200
        assert not log.exists()
        status, reply = http("POST", base + MODEL + "/test", choice)
        assert status == 200 and not reply["ok"] and reply["warning"]
        assert http("PUT", base + MODEL, choice)[0] == 200
    assert [line for line in log.read_text().splitlines() if line != "created"] == ["Please reply with the word OK."]


@pytest.mark.parametrize("field,maximum", [("max_tokens", 1_000_000), ("timeout", 3600)])
def test_a_saved_limit_accepts_the_maximum_and_refuses_one_more(private, field, maximum):
    secrets.set_secret("MY_KEY", KEY)
    local_config(private, "http://127.0.0.1:1/v1")
    with website(private) as base:
        status, state = http("PUT", base + MODEL, {"config": LOCAL, field: maximum})
        assert status == 200 and state["next"][field] == maximum
        assert http("PUT", base + MODEL, {"config": LOCAL, field: maximum + 1})[0] == 400
        assert http("GET", base + MODEL)[1]["next"][field] == maximum


def test_settings_show_the_effective_defaults_when_model_is_omitted(private):
    program = private / "cli"
    program.write_text("#!/bin/sh\nexit 1\n")
    program.chmod(0o700)
    (private / "agent-llm.cli.json").write_text(json.dumps({
        "backend": "claude-cli", "options": {"executable": str(program)}}))
    (private / "agent-llm.api.json").write_text(json.dumps({
        "backend": "anthropic", "api_key_secret": "TEST_KEY"}))
    cli = "private:agent-llm.cli.json"
    with website(private) as base:
        listing = http("GET", base + MODEL + "/backends")[1]
        defaults = {row["config"]: row.get("model") for row in listing["configurations"]}
        assert defaults["private:agent-llm.api.json"] == "claude-opus-5-5"
        assert defaults[cli] == "haiku"
        status, state = http("PUT", base + MODEL, {"config": cli})
        assert status == 200 and state["next"]["model"] == "haiku"
        assert http("POST", base + "/api/new-run", {})[0] == 200
        assert http("GET", base + MODEL)[1]["current"]["model"] == "haiku"


def test_added_backend_configuration_lists_its_public_destination_and_demo_without_starting_it(
        private, tmp_path, monkeypatch):
    from test_llm_backends import discover, other_backend

    secrets.set_secret("OTHER_KEY", KEY)
    module = other_backend(tmp_path, "fixed-replies")
    never = private / "started"
    with module.open("a") as out:
        out.write(f"\ndef factory(settings, api_key):\n    open({str(never)!r}, 'w').close()\n")
    other_backend(tmp_path, "normal", description="Fixture " + KEY, destination="Local runner " + KEY, demo=False)
    discover(tmp_path, monkeypatch)
    for name in ("fixed-replies", "normal"):
        (private / f"agent-llm.{name}.json").write_text(json.dumps({
            "backend": name, "options": {"reply": "private demo content"}}))
    with website(private) as base:
        listing = http("GET", base + MODEL + "/backends")[1]
    assert not never.exists()
    assert "private demo content" not in json.dumps(listing) and KEY not in json.dumps(listing)
    rows = {row["backend"]: row for row in listing["configurations"] if "backend" in row}
    assert rows["fixed-replies"]["demo"] and rows["fixed-replies"]["destination"] == "Local fixed replies"
    assert not rows["normal"]["demo"] and "Local runner" in rows["normal"]["destination"]

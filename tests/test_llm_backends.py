"""Ticket 84. Exercise reviewed LLM backend folders through chat and planner runs."""
import json
import shutil
import site
import subprocess
import sys
import threading
import venv
from pathlib import Path

import pytest

from testbed import agent, run_request, secrets
from testbed.chat_ui import ChatApp, make_server
from testbed.render import render_report
from test_chat_ui import http
from test_libero_environment import fake_libero  # noqa: F401
from test_llm_planner import GOOD_PLAN, planner_request
from test_ssh_runtime import remote, ssh  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "llm_backends"


@pytest.fixture
def example(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "private" / ".env"))
    repo = tmp_path / "testbed-copy"
    shutil.copytree(EXAMPLES / "fixed-replies", repo / "llm_backends" / "offline")
    return Path(shutil.copy(EXAMPLES / "agent-llm.fixed-replies.json", repo / "sample.json"))


def test_terminal_chat_finds_the_copied_example_on_startup(example):
    repo = example.parent
    for name in ("testbed", "model_types", "simulators"):
        shutil.copytree(ROOT / name, repo / name)
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "chat.py", repo / "scripts")
    chat = subprocess.run([sys.executable, "scripts/chat.py", "--llm-config", "sample.json"], cwd=repo,
                          text=True, input="Hi\nquit\n", capture_output=True, timeout=30)
    assert chat.returncode == 0, chat.stdout + chat.stderr
    assert "Hello from the offline demo." in chat.stdout
    assert not list((repo / "llm_backends").rglob("*.pyc"))


def other_backend(repo, folder, **fields):
    path = repo / "llm_backends" / folder
    shutil.copytree(EXAMPLES / "fixed-replies", path)
    manifest = path / "manifest.json"
    manifest.write_text(json.dumps({**json.loads(manifest.read_text()), "name": folder, **fields}))
    return path / "backend.py"


def discover(repo, monkeypatch):
    monkeypatch.setattr(agent, "LLM_BACKENDS", agent.load_llm_backends(repo / "llm_backends"))


def test_chat_names_each_broken_backend_and_keeps_its_other_providers(example, monkeypatch):
    repo = example.parent
    other_backend(repo, "wrong-fields", settings=["model"])
    other_backend(repo, "wrong-key", requires_key=True)
    other_backend(repo, "bad-key", requires_key=1)
    other_backend(repo, "bad-setting", settings=["api_key"])
    other_backend(repo, "bad-description", description=0)
    other_backend(repo, "bad-destination", destination=[])
    other_backend(repo, "bad-demo", demo="false")
    other_backend(repo, "missing-code", module="gone.py")
    other_backend(repo, "wrong-factory").write_text("SETTINGS = ['model', 'options.reply']\nREQUIRES_KEY = False\n"
                                                     "def factory(settings): pass\n")
    other_backend(repo, "crash").write_text("raise RuntimeError('bad import')")
    other_backend(repo, "exit").write_text("raise SystemExit('unsupported interpreter')")
    other_backend(repo, "built-in", name="SCRIPTED-DEMO")
    other_backend(repo, "conflict-1", name="same")
    other_backend(repo, "conflict-2", name="Same")
    other_backend(repo, "escape", module="../../outside.py")
    outside = repo / "outside.py"
    outside.write_text("raise AssertionError('outside file ran')")
    (other_backend(repo, "escape-link").parent / "link.py").symlink_to(outside)
    discover(repo, monkeypatch)

    session = agent.ChatSession(agent.load_llm(example))
    problems = {item.folder.name: item.problem for item in session.gate.skipped_plugins}
    for folder, cause in {"wrong-fields": "settings", "wrong-key": "requires_key", "bad-key": "boolean",
                          "bad-setting": "api_key", "bad-description": "description", "missing-code": "gone.py",
                          "wrong-factory": "factory", "crash": "bad import", "built-in": "built-in",
                          "bad-destination": "destination", "bad-demo": "demo",
                          "conflict-1": "conflict-2", "conflict-2": "conflict-1", "escape": "inside",
                          "escape-link": "outside", "exit": "unsupported interpreter"}.items():
        assert folder in problems, problems
        assert folder in problems[folder] and cause in problems[folder]
    assert "backend.py" in problems["crash"]
    assert "backend.py" in problems["exit"]
    assert session.send("Hello").text == "Hello from the offline demo."
    assert agent.load_llm({"backend": "scripted-demo"}).respond
    for name in ("wrong-fields", "wrong-key", "crash", "escape", "wrong-factory"):
        with pytest.raises(ValueError) as problem:
            agent.load_llm({"backend": name})
        assert problems[name] in str(problem.value)


def test_a_broken_import_cannot_disclose_a_stored_secret_to_chat_or_another_provider(example, monkeypatch):
    from test_agent_model import terminal
    from test_openai_compat import FakeProvider, OpenAICompatibleLLM, text, tool_call

    key = "fixture-private-value"
    secrets.set_secret("OTHER_KEY", key)
    other_backend(example.parent, "bad-import").write_text(f"raise RuntimeError('invalid header {key}')")
    discover(example.parent, monkeypatch)
    fake = FakeProvider(tool_call("list_model_types", {}), text("Listed."))
    app = ChatApp(OpenAICompatibleLLM("http://localhost", "demo", opener=fake), out_dir=example.parent / "runs")
    reply = app.message("List the plugins")
    status, startup = terminal("--llm-config", str(example))
    assert status == 0
    for output in (startup, json.dumps(reply), json.dumps(fake.requests[1]["body"])):
        assert "bad-import" in output and "backend.py" in output and "invalid header" in output
        assert key not in output


def test_chat_can_choose_from_public_descriptions_without_reading_settings_or_keys(example, monkeypatch):
    other_backend(example.parent, "no-client").write_text(
        "SETTINGS = ['model', 'options.reply']\nREQUIRES_KEY = False\n"
        "def factory(settings, api_key): raise AssertionError('cannot connect while listing')\n")
    discover(example.parent, monkeypatch)

    providers = {row["name"]: row for row in agent.describe_llm_backends()}
    assert "Hello from the offline demo." not in json.dumps(providers)
    assert providers["fixed-replies"] == {
        "name": "fixed-replies", "description": "Offline demo with a fixed chat reply and a fixed bowl-to-plate plan.",
        "settings": ["model", "options.reply"], "requires_key": False, "added": True,
    }
    assert providers["anthropic"]["requires_key"] and not providers["anthropic"]["added"]
    assert "options.base_url" in providers["openai-compatible"]["settings"]
    assert "no-client" in providers
    settings = agent.llm_settings(example)
    assert settings["backend"] in providers
    assert agent.ChatSession(agent.load_llm(settings)).send("Hi").text == "Hello from the offline demo."


def keyed_backend(repo, name="uses-key"):
    code = other_backend(repo, name, requires_key=True)
    code.write_text(code.read_text().replace("REQUIRES_KEY = False", "REQUIRES_KEY = True"))
    return code


def test_chat_rejects_undeclared_settings_and_enforces_the_key_requirement(example, monkeypatch):
    keyed_backend(example.parent)
    discover(example.parent, monkeypatch)
    for config, cause in [
        ({"backend": "fixed-replies", "effort": "high"}, "effort"),
        ({"backend": "fixed-replies", "options": {"address": "x"}}, "options.address"),
        ({"backend": "fixed-replies", "options": []}, "options"),
        ({"backend": "fixed-replies", "api_key_secret": "PRIVATE_KEY"}, "does not take"),
        ({"backend": "uses-key"}, "api_key_secret"),
        ({"backend": "uses-key", "api_key_secret": "REQUIRED_KEY"}, "REQUIRED_KEY"),
    ]:
        with pytest.raises(ValueError, match=cause):
            agent.load_llm(config)


def test_added_backend_keys_are_blank_in_chat_and_provider_errors(example, monkeypatch):
    key = "only-in-private-fixture"
    secrets.set_secret("TEST_CHAT_KEY", key)
    code = keyed_backend(example.parent)
    code.write_text(code.read_text() + """
def factory(settings, api_key):
    if settings['model'] == 'unavailable':
        raise RuntimeError('startup failed ' + api_key)
    class Client:
        label = 'demo ' + api_key

        def respond(self, system, messages, tools):
            if 'fail now' in messages[-1]['content']:
                raise RuntimeError('service failed ' + api_key)
            return {'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': 'reply ' + api_key}]}
    return Client()
""")
    discover(example.parent, monkeypatch)
    settings = {"backend": "uses-key", "model": "offline", "api_key_secret": "TEST_CHAT_KEY"}
    with make_server(ChatApp(agent.load_llm(settings), out_dir=example.parent / "runs"), port=0) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            _, state = http("GET", base + "/api/state")
            _, reply = http("POST", base + "/api/message", {"text": "hello"})
            _, error = http("POST", base + "/api/message", {"text": "fail now"})
        finally:
            server.shutdown()
    assert key not in json.dumps([state, reply, error])
    assert reply["reply"] == "reply [secret TEST_CHAT_KEY]"
    assert "service failed" in error["error"]
    with pytest.raises(ValueError, match="startup failed") as failure:
        agent.load_llm(dict(settings, model="unavailable"))
    assert key not in str(failure.value)


def test_an_exiting_provider_cannot_end_terminal_chat_or_print_the_key(example, monkeypatch):
    from scripts.chat import main

    key = "only-in-private-fixture"
    secrets.set_secret("TEST_CHAT_KEY", key)
    code = keyed_backend(example.parent)
    code.write_text(code.read_text() + """
def factory(settings, api_key):
    class Client:
        def respond(self, system, messages, tools):
            raise SystemExit("request failed " + api_key)
    return Client()
""")
    discover(example.parent, monkeypatch)
    example.write_text(json.dumps({"backend": "uses-key", "api_key_secret": "TEST_CHAT_KEY"}))
    output = []
    prompts = iter(["Hi", "quit"])
    assert main(["--llm-config", str(example)], read=lambda _: next(prompts), write=output.append) == 0
    assert "Connection failed" in str(output) and "request failed" not in str(output)
    assert key not in str(output)
    with pytest.raises(RuntimeError) as error:
        agent.ChatSession(agent.load_llm(example)).send("Hi")
    assert str(error.value) == "request failed [secret TEST_CHAT_KEY]"


def test_changed_backend_is_refused_in_open_and_new_conversations(example, monkeypatch):
    discover(example.parent, monkeypatch)
    session = agent.ChatSession(agent.load_llm(example))
    assert session.send("Hi").text == "Hello from the offline demo."
    (example.parent / "llm_backends" / "offline" / "new.txt").write_text("changed")
    with pytest.raises(ValueError, match=r"offline.*new.txt.*Restart"):
        session.send("Hi")
    with pytest.raises(ValueError, match=r"offline.*new.txt.*Restart"):
        agent.load_llm(example)


def test_bad_factory_result_is_rejected_before_the_first_message(example, monkeypatch):
    code = other_backend(example.parent, "bad-client")
    code.write_text(code.read_text() + "\nclass BadClient:\n    def respond(self): pass\n"
                    "def factory(settings, api_key): return BadClient()\n")
    discover(example.parent, monkeypatch)
    with pytest.raises(ValueError, match=r"bad-client.*respond\(system, messages, tools\)"):
        agent.load_llm({"backend": "bad-client"})


def planner(config, **options):
    return planner_request({"adapter": "api-planner", "path": str(config)}, **options)


def test_planner_uses_the_copied_example_and_lists_its_hash_in_both_reports(
        example, fake_libero, monkeypatch):  # noqa: F811
    discover(example.parent, monkeypatch)
    out = example.parent / "results"
    report = run_request(planner(example), output_dir=out)
    assert report["baseline"]["outcome"] == "pass", report["baseline"].get("error")
    assert report["baseline"]["metrics"]["plan"] == GOOD_PLAN
    assert report["model"]["identity"] == {"backend": "fixed-replies", "model": "fixed-demo"}
    backend, = report["plugins"]
    assert backend["kind"] == "LLM backend" and backend["name"] == "fixed-replies"
    assert len(backend["sha256"]) == 64
    assert json.loads((out / "report.json").read_text())["plugins"] == [backend]
    readable = render_report(report)
    assert "LLM backend `fixed-replies`" in readable and backend["sha256"][:16] in readable
    assert not list((example.parent / "llm_backends").rglob("*.pyc"))


def test_planner_checks_the_selected_backend_before_starting(example, monkeypatch):
    keyed_backend(example.parent)
    other_backend(example.parent, "bad-module").write_text("raise ValueError('unusable module')")
    discover(example.parent, monkeypatch)
    for settings, reason in [
        ({"backend": "uses-key"}, "api_key_secret"),
        ({"backend": "bad-module"}, r"bad-module.*backend.py.*unusable module"),
        ({"backend": "fixed-replies", "options": {"typo": True}}, "options.typo"),
    ]:
        example.write_text(json.dumps(settings))
        with pytest.raises(ValueError, match=reason):
            run_request(planner(example))
    example.write_text(json.dumps({"backend": "fixed-replies"}))
    (example.parent / "llm_backends" / "offline" / "backend.py").write_text("raise AssertionError")
    with pytest.raises(ValueError, match=r"fixed-replies.*backend.py.*Restart"):
        run_request(planner(example))


def test_ssh_sends_only_the_planner_backend_with_its_original_folder(
        example, fake_libero, remote, tmp_path, monkeypatch):  # noqa: F811
    home, calls = remote
    # The plugin worker starts Python with -I, so install the fake LIBERO in its own
    # temporary environment alongside the test dependencies instead of using PYTHONPATH.
    env = tmp_path / "remote-python"
    venv.create(env, with_pip=False)
    python = env / "bin" / "python"
    packages = subprocess.check_output([python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                                       text=True).strip()
    (Path(packages) / "test-dependencies.pth").write_text("\n".join([str(fake_libero), *site.getsitepackages()]))
    keyed_backend(example.parent, "private-chat-backend-84")
    other_backend(example.parent, "never-used")
    discover(example.parent, monkeypatch)
    secrets.set_secret("PRIVATE_CHAT_KEY", "private-chat-backend-84-test-credential")
    private = tmp_path / "chat-private.json"
    private.write_text(json.dumps({"backend": "private-chat-backend-84", "model": "agent", "api_key_secret": "PRIVATE_CHAT_KEY",
                                   "options": {"reply": "Private greeting"}}))
    assert agent.ChatSession(agent.load_llm(private)).send("hello").text == "Private greeting"

    local = run_request(planner(example))
    report = run_request(planner(example, runtime=ssh(python=str(python))))
    assert calls() and report["baseline"]["outcome"] == "pass", report["baseline"].get("error")
    assert report["baseline"]["metrics"]["plan"] == GOOD_PLAN
    assert report["plugins"] == local["plugins"]
    assert report["secrets"] == {}
    cache = home / ".cache" / "robot-testbed"
    code, = (cache / "code").iterdir()
    assert [folder.name for folder in (code / "llm_backends").iterdir()] == ["offline"]
    uploaded = b"".join(path.read_bytes() for path in cache.rglob("*") if path.is_file())
    for text in ("private-chat-backend-84", "never-used", "PRIVATE_CHAT_KEY", "Private greeting", "private-chat-backend-84-test-credential"):
        assert text.encode() not in uploaded and text not in json.dumps([calls(), report])


def test_guide_runs_a_planner_on_the_offline_kitchen_recording(example):
    repo = example.parent
    for name in ("testbed", "model_types", "simulators", "examples/llm_backends"):
        shutil.copytree(ROOT / name, repo / name)
    (repo / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "make_demo_recording.py", repo / "scripts")
    (repo / "config").mkdir()
    shutil.copy(example, repo / "config" / "agent-llm.fixed-replies.json")
    subprocess.run([sys.executable, "scripts/make_demo_recording.py"], cwd=repo, check=True, timeout=30)
    subprocess.run([sys.executable, "-c", "from testbed import run_request; "
                    "run_request('examples/llm_backends/planner.json', 'runs/fixed-demo')"],
                   cwd=repo, check=True, timeout=30)
    report = json.loads((repo / "runs" / "fixed-demo" / "report.json").read_text())
    assert report["baseline"]["outcome"] == "pass", report["baseline"].get("error")
    assert report["baseline"]["metrics"]["plan"] == GOOD_PLAN
    assert report["plugins"][0]["name"] == "fixed-replies"


def test_keyed_planner_transport_failures_stay_service_errors(
        example, fake_libero, monkeypatch):  # noqa: F811
    key = "private-planner-key-000"
    secrets.set_secret("PLANNER_KEY", key)
    code = keyed_backend(example.parent)
    code.write_text(code.read_text() + """
def factory(settings, api_key):
    class Client:
        def respond(self, system, messages, tools):
            raise ConnectionError('provider offline ' + api_key)
    return Client()
""")
    discover(example.parent, monkeypatch)
    example.write_text(json.dumps({"backend": "uses-key", "api_key_secret": "PLANNER_KEY"}))
    report = run_request(planner(example))
    baseline = report["baseline"]
    assert baseline["outcome"] == "error", baseline
    assert "could not answer" in baseline["error"] and "provider offline" in baseline["error"]
    assert "[secret PLANNER_KEY]" in baseline["error"] and key not in json.dumps(report)


def test_linked_backend_root_is_skipped_without_importing_external_code(example, tmp_path, monkeypatch):
    root = example.parent / "llm_backends"
    outside = root.rename(tmp_path / "outside")
    root.symlink_to(outside, target_is_directory=True)
    discover(example.parent, monkeypatch)
    session = agent.ChatSession(agent.load_llm({"backend": "scripted-demo"}))
    assert any("llm_backends" in item.problem and "link" in item.problem for item in session.gate.skipped_plugins)
    with pytest.raises(ValueError, match="not available"):
        agent.load_llm(example)

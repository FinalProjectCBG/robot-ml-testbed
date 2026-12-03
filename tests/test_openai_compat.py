"""The "openai-compatible" LLM backend (Gemini's free tier, Groq, OpenRouter, Ollama), against a fake provider."""
import io
import json
import urllib.error

import pytest

from testbed import secrets
from testbed.agent import TOOLS, ChatSession, load_llm
from testbed.openai_compat import OpenAICompatibleLLM
from test_chat_agent import request as make_request

KEY = "AIza-test-secret-key-0000"


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


class FakeProvider:
    """Plays the provider: records each request and answers from a script of messages."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, req, timeout=None):
        self.requests.append({"url": req.full_url, "headers": dict(req.header_items()), "body": json.loads(req.data)})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return io.BytesIO(json.dumps({"choices": [answer]}).encode())


def tool_call(name, arguments, call_id="c1", **extra):
    return {"finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
        dict({"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}, **extra)]}}


def text(answer):
    return {"finish_reason": "stop", "message": {"role": "assistant", "content": answer}}


def test_the_gemini_config_loads_with_the_key_from_the_secrets_file_only():
    secrets.set_secret("GEMINI_API_KEY", KEY)

    llm = load_llm("config/agent-llm.gemini.json")

    assert isinstance(llm, OpenAICompatibleLLM) and llm.url.startswith("https://generativelanguage.googleapis.com/")
    assert KEY not in repr(llm) and "live" in llm.label


def test_a_missing_key_stops_with_the_command_to_set_it():
    with pytest.raises(Exception) as error:
        load_llm("config/agent-llm.gemini.json")
    assert "GEMINI_API_KEY" in str(error.value)


def test_the_agent_loop_runs_on_it_and_proposes_through_the_gate():
    fake = FakeProvider(
        tool_call("list_vulnerabilities", {"model_type": "control-policy"}, extra_content={"google": {"thought_signature": "sig"}}),
        tool_call("propose_request", {"request": make_request()}, call_id="c2"),
        text("Approve to run."))
    llm = OpenAICompatibleLLM("https://example.test/v1", "some-model", api_key=KEY, opener=fake)
    session = ChatSession(llm)

    turn = session.send("Test my policy against bad sensors.")

    assert turn.text == "Approve to run." and turn.proposal is not None
    first, second = fake.requests[0], fake.requests[1]
    assert first["url"] == "https://example.test/v1/chat/completions"
    assert first["headers"]["Authorization"] == f"Bearer {KEY}"
    assert first["body"]["messages"][0]["role"] == "system"
    assert {t["function"]["name"] for t in first["body"]["tools"]} == {t["name"] for t in TOOLS}
    assert KEY not in json.dumps(first["body"])  # the key goes only in the header
    sent_back = second["body"]["messages"]
    assistant = next(m for m in sent_back if m["role"] == "assistant")
    assert assistant["tool_calls"][0]["extra_content"] == {"google": {"thought_signature": "sig"}}  # kept as sent
    tool = next(m for m in sent_back if m["role"] == "tool")
    assert tool["tool_call_id"] == "c1" and "sensor-offset" in tool["content"]


def test_unparseable_tool_arguments_become_an_error_the_model_can_fix():
    fake = FakeProvider(
        {"finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "propose_request", "arguments": "{not json"}}]}},
        text("Sorry, fixed."))
    session = ChatSession(OpenAICompatibleLLM("https://example.test/v1", "m", opener=fake))

    turn = session.send("Test it.")

    assert turn.proposal is None
    tool = next(m for m in fake.requests[1]["body"]["messages"] if m["role"] == "tool")
    assert tool["content"].startswith("Error")


def test_provider_errors_are_reported_without_the_key():
    error = urllib.error.HTTPError("https://example.test/v1/chat/completions", 429, "Too Many Requests", {},
                                   io.BytesIO(f'{{"error": "quota exceeded for key {KEY}"}}'.encode()))
    llm = OpenAICompatibleLLM("https://example.test/v1", "m", api_key=KEY, opener=FakeProvider(error), retries=0)

    with pytest.raises(RuntimeError) as raised:
        llm.respond("system", [{"role": "user", "content": "hi"}], [])

    assert "429" in str(raised.value) and "quota" in str(raised.value) and KEY not in str(raised.value)


def test_a_local_provider_needs_no_key():
    fake = FakeProvider(text("hello"))
    llm = load_llm({"backend": "openai-compatible", "model": "qwen2.5:7b",
                    "options": {"base_url": "http://localhost:11434/v1"}})
    llm._open = fake

    assert llm.respond("s", [{"role": "user", "content": "hi"}], [])["content"][0]["text"] == "hello"
    assert "Authorization" not in fake.requests[0]["headers"]


def overloaded():
    return urllib.error.HTTPError("https://example.test/v1/chat/completions", 503, "Unavailable", {},
                                  io.BytesIO(b'{"error": "This model is currently experiencing high demand."}'))


def test_a_busy_provider_is_retried_with_backoff_then_answers():
    waits = []
    fake = FakeProvider(overloaded(), overloaded(), text("Here is the explanation."))
    llm = OpenAICompatibleLLM("https://example.test/v1", "m", opener=fake, sleep=waits.append, backoff=1.0)

    answer = llm.respond("s", [{"role": "user", "content": "explain"}], [])

    assert answer["content"][0]["text"] == "Here is the explanation." and waits == [1.0, 2.0]


def test_a_provider_that_stays_busy_fails_after_the_retries_and_bad_requests_are_not_retried():
    busy = OpenAICompatibleLLM("https://example.test/v1", "m", opener=FakeProvider(*[overloaded() for _ in range(3)]),
                               retries=2, sleep=lambda s: None)
    with pytest.raises(RuntimeError, match="503"):
        busy.respond("s", [{"role": "user", "content": "hi"}], [])

    bad = urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(b'{"error": "bad schema"}'))
    fake = FakeProvider(bad, text("never reached"))
    with pytest.raises(RuntimeError, match="400"):
        OpenAICompatibleLLM("https://example.test/v1", "m", opener=fake, sleep=lambda s: None).respond("s", [], [])
    assert len(fake.requests) == 1

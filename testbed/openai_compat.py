"""Any chat API in the OpenAI "chat completions" form as an LLM backend ("openai-compatible").

Many providers speak this form, some with a free tier: Google Gemini
(https://generativelanguage.googleapis.com/v1beta/openai), Groq (https://api.groq.com/openai/v1),
OpenRouter, and a local Ollama (http://localhost:11434/v1, no key). So switching the chat
agent between them is a config change only:

    {"backend": "openai-compatible", "model": "gemini-3-flash-preview",
     "api_key_secret": "GEMINI_API_KEY",
     "options": {"base_url": "https://generativelanguage.googleapis.com/v1beta/openai"}}

The key comes only from the secrets file (`load_llm` reads it by the name `api_key_secret`
gives) and is sent only in the Authorization header to `base_url`; it is never logged, and
error messages never include it. The model sees no key.

It answers `respond(system, messages, tools)` like the other backends. Tool turns in the API
backend's form (tool_use and tool_result blocks) become the provider's form (tool_calls, and
role "tool"), and back. Each assistant message the provider sent is kept as it came and sent
back unchanged, so provider fields such as Gemini's thought signatures survive the tool loop.
Uses only Python's standard library.
"""
import json
import time
import urllib.error
import urllib.request

FINISH = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens", "content_filter": "refusal"}
RETRY_STATUS = (429, 500, 502, 503, 504)  # busy or briefly down: worth another try
RAW = "_provider_message"  # where the provider's own assistant message is kept, on the turn's first block


def _text(content):
    if isinstance(content, str):
        return content
    return "\n".join(block.get("text", "") for block in content or [] if block.get("type") == "text")


def to_openai(system, messages, tools):
    """The request body's messages and tools, from API-form messages and tool definitions."""
    converted = [{"role": "system", "content": system}] if system else []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            converted.append({"role": message["role"], "content": content})
            continue
        raw = next((block[RAW] for block in content if RAW in block), None)
        if message["role"] == "assistant":
            if raw is not None:
                converted.append(raw)
                continue
            calls = [block for block in content if block.get("type") == "tool_use"]
            turn = {"role": "assistant", "content": _text(content) or None}
            if calls:
                turn["tool_calls"] = [{"id": call["id"], "type": "function",
                                       "function": {"name": call["name"], "arguments": json.dumps(call.get("input", {}))}}
                                      for call in calls]
            converted.append(turn)
            continue
        results = [block for block in content if block.get("type") == "tool_result"]
        converted += [{"role": "tool", "tool_call_id": result["tool_use_id"], "content": _text(result.get("content"))}
                      for result in results]
        text = _text(content)
        if text:
            converted.append({"role": "user", "content": text})
    functions = [{"type": "function", "function": {"name": tool["name"], "description": tool.get("description", ""),
                                                   "parameters": tool.get("input_schema", {"type": "object"})}}
                 for tool in tools or []]
    return converted, functions


def from_openai(choice):
    """A response choice as {"stop_reason", "content"} in API form; the provider's message is kept on it."""
    message = choice.get("message") or {}
    content = []
    if message.get("content"):
        content.append({"type": "text", "text": message["content"]})
    for number, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function") or {}
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except ValueError:
            arguments = None
        if not isinstance(arguments, dict):  # the tool reports it, and the model can try again
            arguments = {"invalid_arguments": function.get("arguments")}
        content.append({"type": "tool_use", "id": call.get("id") or f"call_{number}",
                        "name": function.get("name", ""), "input": arguments})
    if not content:
        content.append({"type": "text", "text": ""})
    raw = dict(message)
    if raw.get("tool_calls"):  # the ids we use, so the tool results match the calls sent back
        raw["tool_calls"] = [dict(call, id=block["id"]) for call, block in
                             zip(raw["tool_calls"], [b for b in content if b["type"] == "tool_use"])]
    content[0][RAW] = raw
    calls = any(block["type"] == "tool_use" for block in content)
    stop = "tool_use" if calls else FINISH.get(choice.get("finish_reason"), "end_turn")
    return {"stop_reason": stop, "content": content}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A configured endpoint cannot redirect a conversation or bearer token to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OpenAICompatibleLLM:
    def __init__(self, base_url, model, api_key=None, max_tokens=4096, timeout=120, opener=None,
                 retries=4, backoff=3.0, sleep=time.sleep):
        if not base_url or not model:
            raise ValueError("the openai-compatible backend needs options.base_url and model")
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model, self.max_tokens, self.timeout = model, max_tokens, timeout
        self._key = api_key
        self._open = opener or urllib.request.build_opener(_NoRedirects()).open
        self.retries, self.backoff, self._sleep = retries, backoff, sleep
        self.label = f"{model} (live LLM)"

    def __repr__(self):  # never shows the key
        return f"OpenAICompatibleLLM({self.url!r}, {self.model!r})"

    def respond(self, system, messages, tools):
        converted, functions = to_openai(system, messages, tools)
        body = {"model": self.model, "messages": converted, "max_tokens": self.max_tokens}
        if functions:
            body.update(tools=functions, tool_choice="auto")
        headers = {"Content-Type": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        data = json.dumps(body).encode()
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
            try:
                return self._answer(request)
            except urllib.error.HTTPError as error:
                if error.code not in RETRY_STATUS or attempt == self.retries:
                    raise self._failure(error) from None
                self._sleep(self.backoff * 2 ** attempt)  # e.g. Gemini's free tier: "model overloaded" (503)

    def _failure(self, error):
        detail = error.read().decode(errors="replace")[:500]
        if self._key:
            detail = detail.replace(self._key, "[redacted]")
        return RuntimeError(f"{self.model} at {self.url} answered HTTP {error.code}: {detail}")

    def _answer(self, request):
        try:
            with self._open(request, timeout=self.timeout) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError:
            raise  # the caller decides: retry, or report
        except urllib.error.URLError as error:
            raise RuntimeError(f"cannot reach {self.url}: {error.reason}") from None
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"{self.model} sent no answer: {json.dumps(data)[:300]}")
        answer = from_openai(choices[0])
        if data.get("model"):
            answer["model"] = data["model"]
        return answer


def openai_compatible_backend(settings, api_key):
    options = settings.get("options") or {}
    return OpenAICompatibleLLM(options.get("base_url"), settings.get("model"), api_key=api_key,
                               max_tokens=settings.get("max_tokens", 4096), timeout=options.get("timeout", 120))

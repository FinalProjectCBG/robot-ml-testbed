"""The local `claude` CLI as an LLM backend ("claude-cli"), on the user's own Claude login.

    {"backend": "claude-cli", "model": "haiku", "options": {"timeout": 180}}

Each `respond(system, messages, tools)` runs the CLI once in print mode:

    claude -p --model haiku --output-format json --no-session-persistence --tools "" \
        --strict-mcp-config --setting-sources "" --disable-slash-commands --system-prompt <system>

with the conversation on stdin. The CLI's own tools, MCP servers, user and project settings,
skills and saved sessions are all off; it runs in a new empty temporary folder, and its
environment holds only PATH, HOME, the few plain variables a login needs (USER, LOGNAME, LANG,
TMPDIR, SHELL) and, if set, where the CLI keeps its login (CLAUDE_CONFIG_DIR, XDG_CONFIG_HOME) and
how this network reaches the API (the proxy and CA-certificate variables; the CLI needs them on such
a network). The rest of the testbed's environment, which may hold secrets, is not passed on,
and no API key is read or set: the CLI uses whatever login the user already has.

Tools travel as text, the way the transformers backend does it: the system prompt lists them as
JSON and asks for `<tool_call>{"name": ..., "arguments": {...}}</tool_call>` blocks, which become
tool-use blocks again. Earlier tool calls and their results are written into the conversation.
Text a tool read (from a remote machine, say) is written so that it cannot close its result
block, write a tool call or open a [User] turn. Everything the CLI prints is untrusted: only a
JSON result object with a text `result` is accepted, and only well-formed tool calls become tool-use blocks (the agent then checks each one).

This uses the user's own Claude plan, which suits a demo on one person's machine. A real product
should use an API backend with its own key ("anthropic" in config/agent-llm.json); that is a
change to the LLM config only.
"""
import html
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

from .local_llm import parse_tool_calls

# Other wrappers models put tool calls in (seen from Haiku: <function_calls> and <call>); read as <tool_call>.
FUNCTION_CALLS = re.compile(r"<(function_calls|function_call|tool_calls|tool_use|call)>\s*(.*?)\s*</\1>", re.DOTALL)
INVOKE = re.compile(r'<invoke name="([^"]+)">(.*?)</invoke>', re.DOTALL)
PARAMETER = re.compile(r'<parameter name="([^"]+)">(.*?)</parameter>', re.DOTALL)
PASSED_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "TMPDIR", "SHELL",
              # where the login lives, and how this network reaches the API: settings, never secrets
              "CLAUDE_CONFIG_DIR", "XDG_CONFIG_HOME", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy",
              "http_proxy", "no_proxy", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE")
MARKERS = re.compile(r"^\[(User|Assistant)\]", re.MULTILINE)
MAX_ERROR_TEXT = 400

TOOL_RULES = """
# Tools

You can call these tools. Each is given as JSON: its name, what it does and its input schema.

{tools}

To call a tool, write on its own line:
<tool_call>{{"name": "<tool name>", "arguments": {{...}}}}</tool_call>
You may call several tools in one answer. After a tool call, stop and wait: the results come back
in the next message as <tool_result name="..."> blocks. Never write a tool result yourself.
Use only that <tool_call> form for tool calls. When you need no tool, answer in plain text."""


class ClaudeCliError(RuntimeError):
    """The CLI did not give a usable answer (missing, too slow, failed, or printed something else)."""


def _data(text):
    """Text read by a tool (from a remote machine, say): it may not close its block, call a tool or open a turn."""
    for tag in ("</tool_result", "<tool_result", "<tool_call", "</tool_call"):
        text = text.replace(tag, "&lt;" + tag[1:])
    return MARKERS.sub(r"(\1)", text)


def _text(content):
    if isinstance(content, str):
        return content
    parts = []
    for block in content or []:
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
        elif block.get("type") == "tool_use":
            call = {"name": block.get("name"), "arguments": block.get("input") or {}}
            parts.append(f"<tool_call>{json.dumps(call)}</tool_call>")
        elif block.get("type") == "invalid_tool_call":  # shown back, so the model can see what it got wrong
            parts.append(f"<tool_call>{block.get('text', '')}</tool_call>")
        elif block.get("type") == "tool_result":
            error = ' error="true"' if block.get("is_error") else ""
            parts.append(f'<tool_result id="{block.get("tool_use_id")}"{error}>\n{_data(_text(block.get("content")))}\n</tool_result>')
    return "\n".join(part for part in parts if part)


def conversation(messages, names=None):
    """The messages as one text transcript, with each tool result named after its call."""
    names = dict(names or {})
    turns = []
    for message in messages:
        content = message["content"]
        if not isinstance(content, str):
            names.update({block["id"]: block.get("name") for block in content if block.get("type") == "tool_use"})
        text = _text(content)
        for call_id, name in names.items():
            text = text.replace(f'<tool_result id="{call_id}"', f'<tool_result name="{name}" id="{call_id}"')
        speaker = "Assistant" if message["role"] == "assistant" else "User"
        turns.append(f"[{speaker}]\n{text}")
    return "\n\n".join(turns) + "\n\n[Assistant]\n(Write only your next answer.)"


def system_prompt(system, tools):
    if not tools:
        return system
    listed = "\n".join(json.dumps({"name": tool["name"], "description": tool.get("description", ""),
                                   "input_schema": tool.get("input_schema", {})}) for tool in tools)
    return system + "\n" + TOOL_RULES.format(tools=listed)


def _invoke_value(text):
    """A parameter's text; JSON only when it is an object or a list (2024 or true stay text)."""
    text = html.unescape(text.strip())
    if text[:1] in "{[":
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    return text


def as_tool_calls(text):
    """The answer with tool calls written in the other forms models often use (a <function_calls>, <call>, <tool_use>
    or similar block holding JSON, or <invoke name=...> with <parameter name=...>) rewritten as <tool_call> blocks; anything unreadable is left as it
    is, so it shows as an unreadable tool call rather than as a plain answer."""
    def rewrite(match):
        body = match.group(2)
        invokes = INVOKE.findall(body)
        if invokes:
            calls = [{"name": name, "arguments": {key: _invoke_value(value) for key, value in PARAMETER.findall(inner)}}
                     for name, inner in invokes]
        else:
            try:
                calls = json.loads(body)
            except json.JSONDecodeError:
                return f"<tool_call>{body}</tool_call>"
            calls = calls if isinstance(calls, list) else [calls]
            calls = [dict(call, arguments=call["input"]) if isinstance(call, dict) and "arguments" not in call
                     and "input" in call else call for call in calls]
        return "\n".join(f"<tool_call>{json.dumps(call)}</tool_call>" for call in calls)

    return FUNCTION_CALLS.sub(rewrite, text)


def _short(text):
    text = (text or "").strip()
    return text if len(text) <= MAX_ERROR_TEXT else text[:MAX_ERROR_TEXT] + "..."


DEFAULT_MODEL = "haiku"


class ClaudeCliLLM:
    """Claude through the local `claude` CLI (print mode), on the user's own login; no API key."""

    def __init__(self, model=DEFAULT_MODEL, timeout=180, executable="claude", log=None):
        self.model, self.timeout, self.executable = model, timeout, executable
        self.log = log  # called with one line per CLI call (its number and time; never the text)
        self.label = f"{model} via the claude CLI (live LLM)"
        self.calls = 0  # how many times the CLI ran
        self._ids = itertools.count(1)

    def command(self, system):
        return ["-p", "--model", self.model, "--output-format", "json", "--no-session-persistence",
                "--tools", "", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands",
                "--system-prompt", system]

    def respond(self, system, messages, tools):
        program = shutil.which(self.executable)
        if program is None:
            raise ClaudeCliError(f"claude CLI not found: '{self.executable}' is not on PATH")
        env = {name: os.environ[name] for name in PASSED_ENV if name in os.environ}
        self.calls += 1
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="testbed-claude-cli-") as folder:
            try:
                done = subprocess.run([program] + self.command(system_prompt(system, tools)),
                                      input=conversation(messages), capture_output=True, text=True, cwd=folder,
                                      env=env, timeout=self.timeout)
            except subprocess.TimeoutExpired:
                raise ClaudeCliError(f"the claude CLI did not answer within {self.timeout} s") from None
            except OSError as error:  # e.g. the command line is too long for this system
                raise ClaudeCliError(f"could not start the claude CLI: {error}") from None
            finally:
                if self.log:
                    self.log(f"claude CLI call {self.calls} ({self.model}): {time.monotonic() - started:.1f} s")
        if done.returncode != 0:
            raise ClaudeCliError(f"the claude CLI failed with exit code {done.returncode}: "
                                 f"{_short(done.stderr) or _short(done.stdout)}")
        try:
            data = json.loads(done.stdout)
        except json.JSONDecodeError:
            raise ClaudeCliError(f"the claude CLI printed something that is not JSON: {_short(done.stdout)}") from None
        if not (isinstance(data, dict) and data.get("type") == "result" and isinstance(data.get("result"), str)):
            raise ClaudeCliError(f"the claude CLI printed JSON that is not a result: {_short(done.stdout)}")
        if data.get("is_error") or data.get("subtype") not in (None, "success"):
            raise ClaudeCliError(f"the claude CLI answered with an error ({data.get('subtype')}): "
                                 f"{_short(data.get('result'))}")
        answer = parse_tool_calls(as_tool_calls(data["result"]))
        if data.get("model"):
            answer["model"] = data["model"]
        elif isinstance(data.get("modelUsage"), dict) and data["modelUsage"]:
            answer["models"] = list(data["modelUsage"])
        for block in answer["content"]:
            if block["type"] == "tool_use":
                block["id"] = f"cli_{next(self._ids)}"
        return answer


def claude_cli_backend(settings, api_key):
    """LLM backend factory for the claude CLI (no api_key: the CLI uses the user's own login)."""
    options = settings.get("options") or {}
    unknown = set(options) - {"timeout", "executable"}
    if unknown:
        raise ValueError(f"claude-cli options: unknown {', '.join(sorted(unknown))} (options: timeout, executable)")
    timeout, executable = options.get("timeout", 180), options.get("executable", "claude")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError(f"claude-cli options: timeout must be a positive number of seconds, not {timeout!r}")
    if not isinstance(executable, str) or not executable:
        raise ValueError(f"claude-cli options: executable must name the CLI, not {executable!r}")
    return ClaudeCliLLM(model=settings.get("model", DEFAULT_MODEL), timeout=timeout, executable=executable)

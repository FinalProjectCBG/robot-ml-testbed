"""The local user's choice of chat agent. Only names in this server's catalog can cross the UI."""
import hashlib
import json
import re
import shutil
import threading
from importlib.util import find_spec
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from . import agent, secrets
from .claude_cli import DEFAULT_MODEL as CLI_MODEL
from .demo_agent import load_remote_demo
from .local_llm import DTYPES, REPO, verified_model_folder


DEFAULT = {"config": "repo:agent-llm.json"}


def _provider_error(error):
    # A provider error can quote request headers. Keep the HTTP status alone.
    status = re.search(r"HTTP ([0-9]{3})", str(error))
    code = f" (HTTP {status[1]})" if status else ""
    return f"Connection failed{code}. Check the provider and model."


class ChatResponder:
    """Never put a key echoed by a provider into chat history, a tool call or the next prompt."""

    def __init__(self, llm, redact):
        self._llm, self._redact = llm, redact

    def __getattr__(self, name):
        return getattr(self._llm, name)

    def respond(self, system, messages, tools):
        try:
            return self._redact(self._llm.respond(system, messages, tools))
        except Exception as error:
            raise RuntimeError(_provider_error(error)) from None


class Unconfigured:
    """Keep settings accessible on first launch without sending the conversation anywhere."""
    label = "Choose a model"

    def __init__(self, problem):
        self.problem = problem

    def respond(self, system, messages, tools):
        raise ValueError(f"{self.problem} Or open Agent model and choose another configuration for New run.")


EDITABLE = {"model", "effort", "max_tokens", "timeout"}


def _validate(settings, fields):
    options = settings.get("options", {})
    if not isinstance(options, dict):
        raise ValueError("Invalid configuration options.")
    supplied = set(settings) - {"note", "backend", "api_key_secret", "options"}
    supplied.update("options." + key for key in options)
    if supplied - set(fields):
        raise ValueError("This backend does not support those settings.")
    model = settings.get("model")
    if "model" in settings and not agent.valid_model_id(model):
        raise ValueError("Enter a valid model name.")
    if "effort" in settings and settings["effort"] not in ("low", "medium", "high", "xhigh", "max"):
        raise ValueError("Choose a supported effort.")
    tokens = settings.get("max_tokens", 1)
    if type(tokens) is not int or not 1 <= tokens <= 1_000_000:
        raise ValueError("Max tokens must be an integer from 1 to 1,000,000.")
    timeout = options.get("timeout", 1)
    if type(timeout) not in (float, int) or not 0 < timeout <= 3600:
        raise ValueError("Timeout must be positive and at most 3600 seconds.")
    backend = settings["backend"]
    if backend == "transformers":
        path = options.get("path")
        if not isinstance(path, str) or not path.strip() or "\0" in path:
            raise ValueError("Set options.path to an existing local model folder.")
    if backend == "claude-cli":
        program = options.get("executable", "claude")
        if not isinstance(program, str) or not program.strip() or "\0" in program:
            raise ValueError("Set options.executable to a Claude CLI command or path.")
    if backend == "scripted-remote-demo" and "demo" in options:
        if not isinstance(options["demo"], (dict, str)) or not options["demo"]:
            raise ValueError("Set options.demo to a demo configuration or its file path.")
    if backend == "openai-compatible" and not model:
        raise ValueError("The OpenAI-compatible backend needs a model.")
    if backend == "openai-compatible" or "base_url" in options:
        url = options.get("base_url")
        try:
            parsed = urlsplit(url)
            if (not isinstance(url, str) or parsed.scheme not in ("http", "https") or not parsed.hostname
                    or parsed.username is not None or parsed.query or parsed.fragment or parsed.port == 0
                    or not url.isprintable() or any(c.isspace() for c in url) or "\\" in url):
                raise ValueError()
        except (TypeError, ValueError, AttributeError):
            raise ValueError("Use an HTTP(S) base_url without credentials, query or fragment.") from None


def _requirements(settings, key, status):
    if status == "missing":
        return f"Missing {key}. Run python scripts/manage_secrets.py set {key}"
    if key:
        try:
            secrets.resolve([key])
        except ValueError:
            return f"Reset {key} with python scripts/manage_secrets.py set {key}"
    options = settings.get("options", {})
    backend = settings["backend"]
    packages = []
    if backend == "claude-cli":
        program = options.get("executable", "claude")
        if not shutil.which(program):
            return f"Install the Claude CLI and sign in. Cannot find {program}."
    if backend == "anthropic":
        packages = ["anthropic"]
    if backend == "scripted-remote-demo":
        try:
            demo = load_remote_demo(options.get("demo"))
            if not isinstance(demo, dict) or not demo.get("model") or not demo.get("machine"):
                raise ValueError()
        except (ValueError, OSError, TypeError):
            return "Check options.demo. The scripted remote demo needs a valid demo configuration."
    if backend == "transformers":
        if "sha256" in options and (not isinstance(options["sha256"], str)
                                    or not re.fullmatch("[a-fA-F0-9]{64}", options["sha256"])):
            return "Set options.sha256 to the 64-digit hexadecimal model folder hash."
        path = options["path"]
        try:
            is_folder = (REPO / path).is_dir()
        except OSError:
            return "Cannot access options.path. Choose a readable local model folder."
        if not is_folder:
            return f"Set options.path to an existing local model folder. Cannot find {path}."
        if options.get("dtype", "bfloat16") not in DTYPES or type(options.get("load_in_4bit", False)) is not bool:
            return "Check the local model dtype and load_in_4bit settings."
        packages = ["torch", "transformers", "accelerate"]
        if options.get("load_in_4bit"):
            packages.append("bitsandbytes")
    missing = [pkg for pkg in packages if find_spec(pkg) is None]
    if missing:
        return "Missing packages. Run python -m pip install " + " ".join(missing)


def _describe(name, settings):
    backend = settings["backend"]
    key = settings.get("api_key_secret")
    status = secrets.status([key])[key] if key else None
    options = settings.get("options", {})
    provider = agent.LLM_BACKENDS[backend]
    destination = options.get("base_url") or provider.destination or {
        "anthropic": agent.ANTHROPIC_URL,
        "transformers": options.get("path"),
        "claude-cli": options.get("executable", "claude"),
        "scripted-demo": "Local scripted demo",
        "scripted-remote-demo": "Local scripted remote demo",
    }.get(backend, "See the backend configuration")
    default_model = {"anthropic": agent.ANTHROPIC_MODEL, "claude-cli": CLI_MODEL}.get(backend)
    return {"config": name, "backend": backend, "model": settings.get("model", default_model),
            "destination": secrets.Redactor(secrets.read_all()).text(destination),
            "effort": settings.get("effort"), "max_tokens": settings.get("max_tokens"), "timeout": options.get("timeout"),
            "demo": provider.demo or backend in ("scripted-demo", "scripted-remote-demo"),
            "key": key, "key_status": status,
            "problem": _requirements(settings, key, status)}


def _config_text(path):
    try:
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    except OSError:
        pass
    return b""


class AgentModels:
    def __init__(self, config=None):
        private = Path.home() / ".config" / "robot-testbed"
        self.files = {f"{source}:{file.name}": file
                      for source, folder in (("repo", agent.DEFAULT_LLM_CONFIG.parent), ("private", private))
                      for file in sorted(folder.glob("agent-llm*.json")) if not file.is_symlink() and file.is_file()}
        self.saved = private / "agent-selection.json"
        self.locked = config is not None
        if self.locked:
            path = Path(config)
            self.next = {"config": "explicit:" + path.name}
            self.files[self.next["config"]] = path
        elif self.saved.exists():
            try:
                self.next = json.loads(self.saved.read_text())
            except (ValueError, OSError):
                raise ValueError("Cannot read agent-selection.json. Repair it or start with --llm-config FILE.") from None
        else:
            self.next = DEFAULT
        # A later disk edit must never change the destination the user saw.
        self.digests = {name: hashlib.sha256(_config_text(path)).digest() for name, path in self.files.items()}

    def _settings(self, selection):
        if not isinstance(selection, dict) or set(selection) - EDITABLE - {"config"}:
            raise ValueError("Only the configuration, model, effort and limits can be changed.")
        name = selection.get("config")
        if not isinstance(name, str) or name not in self.files:
            raise ValueError("Configuration not found. Choose a listed configuration.")
        raw = _config_text(self.files[name])
        if hashlib.sha256(raw).digest() != self.digests[name]:
            raise ValueError("Configuration has changed. Check it and restart the chat.")
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError()
            settings = agent.llm_settings(data)
        except agent.BrokenBackend:
            raise
        except (OSError, ValueError, TypeError):
            raise ValueError("Invalid or unreadable agent configuration. Check the file and backend.") from None
        if secrets.named_in([settings, selection]):
            raise ValueError("Do not include a secret in agent settings.")
        if not isinstance(settings.get("options", {}), dict):
            raise ValueError("Options must be a JSON object.")
        settings.update({k: selection[k] for k in ("model", "effort", "max_tokens") if k in selection})
        if "timeout" in selection:
            settings.setdefault("options", {})["timeout"] = selection["timeout"]
        _validate(settings, agent.LLM_BACKENDS[settings["backend"]].settings)
        return settings

    def _row(self, selection):
        name = selection["config"]
        try:
            return _describe(name, self._settings(selection))
        except ValueError as error:
            return secrets.Redactor(secrets.read_all())({"config": name, "problem": str(error)})

    def catalog(self):
        return {"backends": secrets.Redactor(secrets.read_all())(agent.describe_llm_backends()),
                "configurations": [self._row({"config": name}) for name in self.files]}

    def state(self):
        return {"current": self.current, "next": self._row(self.next), "locked": self.locked}

    def _ready(self, selection):
        settings = self._settings(selection)
        row = _describe(selection["config"], settings)
        if row["problem"]:
            raise ValueError(row["problem"])
        return settings

    def test_connection(self, selection):
        settings = self._ready(selection)
        deadline = 15
        result = {}

        def check():
            try:
                llm = agent.load_llm(settings, config_name=self.files[selection["config"]].name)
                if settings["backend"] == "openai-compatible":
                    llm.retries = 0
                if settings["backend"] in ("claude-cli", "openai-compatible"):
                    llm.timeout = min(llm.timeout, deadline)
                if settings["backend"] == "anthropic":
                    llm.client = llm.client.with_options(timeout=deadline, max_retries=0)
                reply = llm.respond("", [{"role": "user", "content": "Please reply with the word OK."}], [])
                blocks = reply.get("content") if isinstance(reply, dict) else None
                if (not isinstance(blocks, list) or reply.get("stop_reason") != "end_turn"
                        or not all(isinstance(block, dict) for block in blocks)
                        or not any(block.get("type") == "text" and isinstance(block.get("text"), str)
                                   and block["text"].strip() for block in blocks)):
                    result.update(ok=False, warning="The provider returned an empty or invalid reply.")
                else:
                    result.update(ok=True)
            except Exception as error:
                result.update(ok=False, warning=_provider_error(error))

        worker = threading.Thread(target=check, daemon=True)
        worker.start()
        worker.join(deadline)
        return result or {"ok": False, "warning": f"No response in {deadline} seconds."}

    def choose(self, selection):
        if self.locked:
            raise ValueError("Started with --llm-config. Restart without it to switch agents.")
        settings = self._ready(selection)
        if settings["backend"] == "transformers":
            try:
                verified_model_folder(settings)
            except OSError:
                raise ValueError("Cannot read the local model folder to verify options.sha256.") from None
        if settings["backend"] in agent.LLM_BACKENDS.added:
            # Folder factories check their own settings and imports. Only respond sends a prompt.
            try:
                agent.load_llm(settings, config_name=self.files[selection["config"]].name)
            except ValueError as error:
                detail = secrets.Redactor(secrets.read_all()).text(str(error))[:300]
                raise ValueError(f"Cannot start this backend. Check its settings and dependencies. {detail}") from None
        self.saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile("w", dir=self.saved.parent, delete=False) as file:
            json.dump(selection, file)
        Path(file.name).replace(self.saved)
        self.next = selection
        return self.state()

    def start(self, *, website=False):
        try:
            return self._load(website)
        except (ValueError, OSError, ImportError) as error:
            name = self.next.get("config") if isinstance(self.next, dict) else None
            if not isinstance(name, str) or not re.fullmatch(r"[a-z]+:[a-zA-Z0-9_.-]+", name):
                name = "agent-selection.json"
            message = secrets.Redactor(secrets.read_all()).text(f"{name}: {error}")
            raise ValueError(f"{message} Fix the configuration or start with --llm-config FILE.") from None

    def _load(self, website):
        settings = self._settings(self.next)
        name = self.next["config"]
        row = _describe(name, settings)
        if row["problem"]:
            if not (website and self.next is DEFAULT):
                raise ValueError(row["problem"])
            llm = Unconfigured(row["problem"])
        else:
            redact = secrets.Redactor(secrets.read_all())
            llm = ChatResponder(agent.load_llm(settings, config_name=self.files[name].name), redact)
        self.current = row
        return llm, [row["key"]] if row["key"] else []

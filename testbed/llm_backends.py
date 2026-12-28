"""Trusted LLM providers added as folders (ADR 0008)."""
import inspect
import re
import runpy
from dataclasses import dataclass
from pathlib import Path

from .plugin_folders import added_sha256, read_manifest
from .secrets import Redactor


@dataclass(frozen=True)
class Backend:
    """A callable factory and its public, configuration-independent description."""
    factory: object
    description: str
    settings: tuple
    requires_key: bool = False
    destination: str = None
    demo: bool = False

    def __call__(self, settings, api_key):
        return self.factory(settings, api_key)


def _check_call(function, where, signature, *args):
    """Check the call shape without running a provider or making a connection."""
    try:
        if inspect.iscoroutinefunction(function):
            raise TypeError("the function must be synchronous")
        inspect.signature(function).bind(*args)
    except (ValueError, TypeError) as error:
        raise ValueError(f"{where}: expected {signature}: {error}") from error


class ProviderError(RuntimeError):
    """Preserve the error category a planner uses to distinguish an outage from a failed plan."""

    def __init__(self, error, redact):
        super().__init__(redact.text(str(error)))
        self.provider_error = type(error).__name__
        self.status_code = getattr(error, "status_code", None)


class FolderLLM:
    """Keep an added provider's key out of chat replies, labels and errors."""

    def __init__(self, backends, settings, api_key):
        self.backends, self.name = backends, settings["backend"]
        added_sha256(backends, self.name)
        self.redact = Redactor({settings["api_key_secret"]: api_key} if api_key else {})
        try:
            self.client = backends[self.name](settings, api_key)
            _check_call(getattr(self.client, "respond", None), backends.added[self.name][0],
                        "respond(system, messages, tools)", "", [], [])
            self.label = self.redact(getattr(self.client, "label", None))
            self.scripted = bool(getattr(self.client, "scripted", False))
        except (Exception, SystemExit) as error:
            raise ValueError(self.redact.text(str(error))) from None

    def respond(self, system, messages, tools):
        added_sha256(self.backends, self.name)
        try:
            return self.redact(self.client.respond(system, messages, tools))
        except Exception as error:
            raise ProviderError(error, self.redact) from None


def load_backend(folder):
    """Load a factory without creating a client or fetching credentials."""
    manifest, where = read_manifest(folder, ["name", "description", "module", "settings", "requires_key"])
    for field in ("description", "destination"):
        if field in manifest and (not isinstance(manifest[field], str) or not manifest[field].strip()):
            raise ValueError(f"{where}: {field} must be nonempty text")
    for field in ("requires_key", "demo"):
        if field in manifest and not isinstance(manifest[field], bool):
            raise ValueError(f"{where}: {field} must be a boolean")
    fields = manifest["settings"]
    if not isinstance(fields, list):
        raise ValueError(f"{where}: settings must be a list")
    for field in fields:
        if not isinstance(field, str) or not re.fullmatch(r"model|effort|max_tokens|options\.[a-zA-Z_]\w*", field):
            raise ValueError(f"{where}: unknown setting {field!r}")
    if len(set(fields)) != len(fields):
        raise ValueError(f"{where}: settings must be unique")
    module = manifest["module"]
    if not isinstance(module, str) or Path(module).is_absolute() or ".." in Path(module).parts:
        raise ValueError(f"{where}: module {module!r} must name a file inside the plugin folder")
    path = (folder / module).resolve()
    if folder.resolve() not in path.parents or path.suffix != ".py" or not path.is_file():
        raise ValueError(f"{where}: module {module!r} must name a Python file inside the plugin folder")
    try:
        namespace = runpy.run_path(str(path))
    except (Exception, SystemExit) as error:
        raise ValueError(f"{path}: could not load backend: {error!r}") from error
    for key in ("settings", "requires_key"):
        value = namespace.get(key.upper())
        if type(value) is not type(manifest[key]) or value != manifest[key]:
            raise ValueError(f"{where}: {key} must match {key.upper()} in {path}")
    factory = namespace.get("factory")
    _check_call(factory, path, "factory(settings, api_key)", {}, None)
    return manifest["name"], Backend(factory, manifest["description"], tuple(fields), manifest["requires_key"],
                                     manifest.get("destination"), manifest.get("demo", False))

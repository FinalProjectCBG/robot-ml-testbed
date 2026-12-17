"""Secrets: named in manifests and requests, valued only in a private .env file outside the repository.

The file defaults to ~/.config/robot-testbed/.env; ROBOT_TESTBED_ENV_FILE moves it (never
into the repository). Values are read at run time and handed to the runtime; nothing
else in the testbed holds them. Anything that could be written (reports, step logs,
error messages, what a model prints) passes through `Redactor`, which replaces each
value with "[secret NAME]". The shell environment is not a source: only the file is,
so what a run used is always what `status` reports.

Limit of the local runtime: it blanks what a model writes through sys.stdout and
sys.stderr, but not output that bypasses them (a logging handler made before the run,
or a C extension writing to the file descriptor). For a model that may print its
secrets, use the Docker runtime: the container's output is captured and only ever
used, blanked, in error messages.
"""
import json
import os
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_FILE = Path.home() / ".config" / "robot-testbed" / ".env"
NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
MIN_LENGTH = 6  # shorter values could match ordinary text, so they cannot be blanked reliably


def env_file():
    path = Path(os.environ.get("ROBOT_TESTBED_ENV_FILE") or DEFAULT_FILE).expanduser().resolve()
    if path == REPO or REPO in path.parents:
        raise ValueError(f"the secrets file must be outside the repository, not '{path}'")
    return path


def check_name(name):
    if not isinstance(name, str) or not NAME.match(name):
        raise ValueError(f"secret name {name!r} must be upper-case letters, digits and '_', not starting with a digit")
    return name


def _parse_value(raw):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    return raw


def read_all():
    """Every name and value in the secrets file (empty if there is none)."""
    path = env_file()
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, raw = line.partition("=")
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        if NAME.match(name):
            values[name] = _parse_value(raw)
    return values


def _write(values):
    path = env_file()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Always quoted, so the reader's one-pair unquoting gives back exactly what was set.
    text = "".join(f"{name}='{value}'\n" for name, value in sorted(values.items()))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o600)  # also when the file existed with looser permissions


def set_secret(name, value):
    check_name(name)
    if not isinstance(value, str) or "\n" in value or len(value) < MIN_LENGTH:
        raise ValueError(f"the value for {name} is too short (at least {MIN_LENGTH} characters) or has a line break")
    values = read_all()
    values[name] = value
    _write(values)


def unset_secret(name):
    check_name(name)
    values = read_all()
    if values.pop(name, None) is not None:
        _write(values)


def status(names=None):
    """{name: "set" | "missing"} for the given names (default: every name in the file). Never values."""
    values = read_all()
    names = sorted(values) if names is None else names
    return {check_name(name): ("set" if values.get(name) else "missing") for name in names}


def resolve(names, *, required=True):
    """Resolve named secrets. For redaction without execution, only existing values are needed."""
    if not names:
        return {}
    for name in names:
        check_name(name)
    values = read_all()
    if not required:
        names = [name for name in names if values.get(name)]
    missing = [name for name in names if not values.get(name)]
    if missing:
        raise ValueError(
            f"missing secrets: {', '.join(missing)}; set them with 'python scripts/manage_secrets.py set NAME' "
            f"(stored in {env_file()})"
        )
    short = [name for name in names if len(values[name]) < MIN_LENGTH]
    if short:
        raise ValueError(f"secrets too short to blank reliably (at least {MIN_LENGTH} characters): {', '.join(short)}")
    return {name: values[name] for name in names}


def _texts(data):
    if isinstance(data, str):
        yield data
    elif isinstance(data, dict):
        for key, item in data.items():
            yield from _texts(key)
            yield from _texts(item)
    elif isinstance(data, (list, tuple)):
        for item in data:
            yield from _texts(item)


def named_in(data):
    """The names of the secrets whose value appears in `data` (text, or nested data), sorted. Never values."""
    texts = list(_texts(data))
    return sorted(name for name, value in read_all().items()
                  if len(value) >= MIN_LENGTH and any(value in text for text in texts))


class Redactor:
    """Replaces every secret value in text or nested data with "[secret NAME]"."""

    def __init__(self, values):
        # Each value as written, and as repr() and JSON escape it (error messages are repr'd).
        # Longest first, so a value that contains another is replaced whole.
        forms = set()
        for name, value in values.items():
            if value:
                for form in (value, repr(value)[1:-1], json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]):
                    forms.add((form, f"[secret {name}]"))
        self.pairs = sorted(forms, key=lambda p: -len(p[0]))

    def text(self, value):
        for secret, label in self.pairs:
            value = value.replace(secret, label)
        return value

    def __call__(self, value):
        if not self.pairs:
            return value
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, dict):
            return {self(key): self(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self(item) for item in value]
        return value


class RedactingStream:
    """Wraps a text stream (stdout, stderr) so secret values printed to it are blanked."""

    def __init__(self, stream, redactor):
        self.stream, self.redactor = stream, redactor

    def write(self, text):
        return self.stream.write(self.redactor.text(text))

    def __getattr__(self, name):
        return getattr(self.stream, name)

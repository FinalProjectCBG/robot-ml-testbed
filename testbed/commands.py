"""Command approval (ADR 0005): the agent proposes a shell command for one remote machine; the user runs it once.

The agent's `propose_command` tool only records a proposal: the machine, the exact command text and the
agent's reason. The user sees them on a command approval card and clicks Run once or Reject. Running needs
the digest of the machine and the full line that runs there, which the card holds folded, so an edited
command runs nothing; one approval runs the command once.
"""
import hashlib
import posixpath
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from . import secrets as secret_store
from .machines import blank_secrets

TIMEOUT = 120  # seconds a command may take
# What a Fetch runs THERE, with the machine's Python: it writes the file named by its first argument to standard
# output if it is still a regular file (a symlink is not followed) of at most the size listed (its second argument).
FETCH_READER = """\
import os, stat, sys
path, size = sys.argv[1], int(sys.argv[2])
try:
    handle = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except OSError as error:
    sys.exit(f"{error.strerror}: {path} (a symlink is not followed)")
status = os.fstat(handle)
if not stat.S_ISREG(status.st_mode):
    sys.exit(f"{path} is not a regular file")
if status.st_size > size:
    sys.exit(f"{path} is {status.st_size} bytes now, more than the {size} bytes listed")
with os.fdopen(handle, "rb") as source:
    for chunk in iter(lambda: source.read(1 << 20), b""):
        sys.stdout.buffer.write(chunk)
"""
FETCH_TIMEOUT = 3600  # seconds a Fetch of a large file may take
OUTPUT_START = 400  # characters of output the collapsed card shows
MAX_OUTPUT = 20_000  # characters of output kept, shown and given to the agent; the rest is dropped


@dataclass
class CommandProposal:
    id: str
    machine: str
    command: str  # the exact text the agent proposed, shown to the user
    reason: str
    line: str  # the exact line that runs there, folded on the card: the command inside its remote time limit
    time_limit: int  # the time limit of that line, in seconds
    digest: str  # sha256 of the machine's name and the line: approving means approving these
    folders: tuple = ()  # the machine's allowed folders when it was proposed
    state: str = "waiting"  # waiting, then running and ran (or failed, if it could not be run); or rejected; or replaced
    result: dict = field(default=None)
    fetch: dict = None  # a Fetch of a run's remote file: {"path", "size", "to", "run_folder"}; its output is saved, never shown

    @property
    def outside(self):
        """The paths the command names outside the user's folders (see `paths_outside`). For a Fetch, only the file
        it copies is judged: the testbed wrote the rest of its command, which names the machine's Python."""
        if self.fetch is not None:
            return paths_outside(shlex.quote(self.fetch["path"]), self.folders)
        return paths_outside(self.command, self.folders)

    @property
    def warning(self):
        """The card's ⚠ line, or None."""
        if not self.outside:
            return None
        return (f"⚠ Touches {', '.join(self.outside)}, outside your folders on {self.machine} "
                f"({', '.join(self.folders) or 'none set'})")


def fetch_command(python, path, size):
    """The command a Fetch of the remote file `path`, listed with `size` bytes, runs with the machine's `python`."""
    return f"{shlex.quote(python)} -I -c {shlex.quote(FETCH_READER)} {shlex.quote(path)} {int(size)}"


def command_digest(machine, command):
    return hashlib.sha256(f"{machine}\n{command}".encode()).hexdigest()


def _normal(path):
    """A path with '.', '..' and doubled or trailing '/' resolved as text ('~' kept as the start); None for a
    '~' path whose '..' climbs out of the home folder (where to, is not known here)."""
    if path.startswith("~"):
        user, _, rest = path.partition("/")
        rest = posixpath.normpath(rest or ".")
        if rest == ".." or rest.startswith("../"):
            return None
        return user if rest == "." else f"{user}/{rest}"
    return posixpath.normpath(path)


def paths_outside(command, folders):
    """The absolute and '~' paths a command names that lie outside `folders`: the heuristic behind the ⚠ line.

    The command is split into words as the shell would (quotes, and operators such as '>' and '&&'); each word,
    and each part of it after an '=', that starts with '/' or '~' is a path. Paths are compared as text after
    resolving '.' and '..'. Relative paths, symlinks and paths built by the shell (variables, globs, `cd`)
    are not judged, and a '~' path counts as inside only for a folder written with '~'.
    """
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:  # e.g. an unclosed quote
        words = command.split()
    allowed = [folder for folder in map(_normal, folders) if folder]
    outside = []
    for word in words:
        for part in word.split("="):
            if not part.startswith(("/", "~")):
                continue
            path = _normal(part)
            inside = path is not None and any(path == folder or path.startswith(folder.rstrip("/") + "/")
                                              for folder in allowed)
            path = path or part
            if not inside and path not in outside:
                outside.append(path)
    return outside


class CommandApprovals:
    """The agent's proposed commands. Only the user's approval (`take`) lets one run."""

    def __init__(self, machines, earlier=0):
        self.machines = machines
        self.proposals = {}
        self.earlier = earlier  # how many commands earlier conversations had: numbers go on, so none is used twice

    def propose(self, machine, command, reason, fetch=None):
        """Keep a proposed command for the user to see. Raises ValueError naming the problem.

        `fetch` ({"path", "size", "to"}) marks the Fetch of a run's remote file: its output is saved to `to`."""
        if machine not in self.machines:
            raise ValueError(f"no remote machine {machine!r} (registered: {', '.join(sorted(self.machines))})")
        if not isinstance(command, str) or not command.strip():
            raise ValueError("give the exact shell command to run")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("give the reason for running this command")
        named = secret_store.named_in(command)
        if named:  # it would end up in shell history and logs there
            raise ValueError(f"the command contains the value of the secret {', '.join(named)}; never put a secret's "
                             "value in a command")
        for older in self.proposals.values():  # only the newest command can run: an approval means the card on screen
            if older.state == "waiting":
                older.state = "replaced"
        time_limit = FETCH_TIMEOUT if fetch is not None else TIMEOUT
        line = self.machines[machine].limited(command, time_limit)
        proposal = CommandProposal(id=f"C{self.earlier + len(self.proposals) + 1}", machine=machine, command=command, reason=reason,
                                   line=line, time_limit=time_limit, digest=command_digest(machine, line),
                                   folders=tuple(self.machines[machine].allowed_folders()), fetch=fetch)
        self.proposals[proposal.id] = proposal
        return proposal

    def take(self, command_id, digest):
        """The user's Run once: check the approval against the card shown and mark the command as running.

        Returns the command proposal; raises ValueError if this approval may not run it."""
        proposal = self.proposals.get(command_id)
        if proposal is None:
            raise ValueError(f"no command '{command_id}'")
        if proposal.state == "replaced":
            raise ValueError("a newer command replaced this one; run the command shown now")
        if proposal.state != "waiting":  # one approval, one run
            raise ValueError(f"command '{command_id}' was already {'rejected' if proposal.state == 'rejected' else 'run'}")
        if digest != proposal.digest:
            raise ValueError("this approval does not match the command the user was shown")
        proposal.state = "running"
        return proposal

    def reject(self, command_id):
        """The user's Reject: the command never runs. Returns the command proposal."""
        proposal = self.proposals.get(command_id)
        if proposal is None:
            raise ValueError(f"no command '{command_id}'")
        if proposal.state != "waiting":
            raise ValueError(f"command '{command_id}' is no longer waiting (it is {proposal.state})")
        proposal.state = "rejected"
        return proposal


def command_tool(machines):
    """The agent's command tool (none if no remote machine is registered)."""
    if not machines:
        return []
    return [{
        "name": "propose_command",
        "description": "Propose one shell command to run on a remote machine, for anything the read-only tools "
                       "cannot do. It does not run it: the user is shown the machine, the exact command and your "
                       "reason, and may run it once or reject it. Nothing you write approves it. Its output comes "
                       "back later in the conversation, marked as untrusted data from the remote machine. Never "
                       "put a secret's value in a command. A command never starts a test run: only a request "
                       "proposed with propose_request and approved by the user does.",
        "input_schema": {
            "type": "object",
            "properties": {
                "machine": {"type": "string", "enum": sorted(machines), "description": "The remote machine's name."},
                "command": {"type": "string", "description": "The exact shell command (run with sh)."},
                "reason": {"type": "string", "description": "Why you need it, for the user."},
            },
            "required": ["machine", "command", "reason"],
            "additionalProperties": False,
        },
    }]


def fetch(proposal, machine, run_folder):
    """Run an approved Fetch once (see `_fetch`). If it cannot even be started, it is marked failed, with why."""
    return _or_failed(proposal, lambda: _fetch(proposal, machine, run_folder))


def run(proposal, machine):
    """Run an approved command once (see `_run`). If it cannot even be started, it is marked failed, with why:
    it never stays "running", and it cannot run or be rejected after."""
    return _or_failed(proposal, lambda: _run(proposal, machine))


def _or_failed(proposal, attempt):
    try:
        return attempt()
    except Exception as error:  # e.g. no ssh here
        proposal.result = {"exit_status": None, "output": "", "output_start": "", "truncated": False,
                           "timed_out": False, "note": blank_secrets(f"it could not be run: {error}")}
        proposal.state = "failed"
        return proposal.result


def _fetch(proposal, machine, run_folder):
    """Run an approved Fetch once: its output (the remote file) is saved into the run's folder, never shown or
    given to the agent. Returns its result (also kept on the proposal)."""
    to = Path(run_folder) / proposal.fetch["to"]
    to.parent.mkdir(parents=True, exist_ok=True)
    code, error = machine.run_command_to_file(proposal.line, to, timeout=FETCH_TIMEOUT, max_bytes=proposal.fetch["size"])
    proposal.result = {"exit_status": code, "timed_out": code is None}
    if code == 0:
        proposal.result.update(saved_to=proposal.fetch["to"], size=to.stat().st_size)
    else:
        proposal.result["note"] = blank_secrets(error or ("stopped at the time limit" if code is None else "it failed"))
    proposal.state = "ran"
    return proposal.result


def _run(proposal, machine):
    """Run an approved command once on its machine. Returns its result (also kept on the proposal)."""
    redactor = secret_store.Redactor({name: value for name, value in secret_store.read_all().items()
                                      if len(value) >= secret_store.MIN_LENGTH})
    forms = [form for form, _ in redactor.pairs]  # each value as written, and escaped as repr() and JSON write it
    # So a form at the limit is still whole when blanked, and what is dropped after the cut (below) lies past it.
    margin = 2 * max((len(form.encode()) for form in forms), default=0)
    code, raw, cut = machine.run_command(proposal.line, timeout=TIMEOUT, max_bytes=MAX_OUTPUT + margin)
    output = redactor(raw.decode(errors="replace"))  # before any cut, so no part of a value shows
    if cut and forms:  # a form the byte cut split was not blanked: its first part is in the last characters
        output = output[:max(0, len(output) - (max(map(len, forms)) - 1))]
    truncated = cut or len(output) > MAX_OUTPUT
    output = output[:MAX_OUTPUT]
    proposal.result = {"exit_status": code, "output": output, "output_start": output[:OUTPUT_START],
                       "truncated": truncated, "timed_out": code is None}
    notes = ([f"stopped at the time limit of {TIMEOUT} s"] if code is None else []) + (
        [f"output cut to its first {MAX_OUTPUT} characters"] if truncated else [])
    if notes:
        proposal.result["note"] = "; ".join(notes)
    proposal.state = "ran"
    return proposal.result

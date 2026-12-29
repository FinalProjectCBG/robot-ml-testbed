"""A program started from a launch recipe that speaks JSON lines (ADR 0006).

Shared by model processes (testbed/model_process.py) and environment processes
(testbed/environment_process.py). The testbed starts the program with the recipe's setup
lines and start command in one shell, in a session of its own, and the two exchange one
JSON object per line over its standard input and output. The first message is `hello`,
answered once the program is ready, within its start-up limit; the last is `close`.
What the program prints to standard error is kept in a file, secret values blanked.
"""
import json
import os
import queue
import re
import signal
import subprocess
import tempfile
import threading
from pathlib import Path

RECIPE_FIELDS = ("setup", "start", "resources")
STDERR_TAIL = 2000  # characters of standard error quoted when a process fails


class ProcessFailure(Exception):
    """The process broke: it crashed, or did not answer within a time limit."""


class StartupFailure(ProcessFailure):
    """The process never became ready. Do not retry it for a later scenario."""

    def __init__(self, message, role="environment"):
        super().__init__(message)
        self.role = role


def check_recipe(recipe):
    """Raise ValueError if a launch recipe is malformed."""
    if not isinstance(recipe, dict) or set(recipe) - set(RECIPE_FIELDS):
        raise ValueError(f"'launch_recipe' must be an object with {', '.join(RECIPE_FIELDS)}")
    if not (isinstance(recipe.get("start"), str) and recipe["start"].strip()):
        raise ValueError("'launch_recipe.start' must be the command that starts it")
    setup = recipe.get("setup") or []
    if not (isinstance(setup, list) and all(isinstance(line, str) for line in setup)):
        raise ValueError("'launch_recipe.setup' must be a list of shell lines")
    if not isinstance(recipe.get("resources") or {}, dict):
        raise ValueError("'launch_recipe.resources' must be an object, e.g. {\"gpus\": 1}")


def check_time_limits(limits, names, what):
    """Raise ValueError unless `limits` gives each of `names` as a positive number of seconds."""
    if not isinstance(limits, dict):
        raise ValueError(f"{what} needs 'time_limits' with {', '.join(names)} (seconds); there are no defaults")
    unknown = set(limits) - set(names)
    if unknown:
        raise ValueError(f"'time_limits' has unknown fields: {', '.join(sorted(unknown))}")
    for name in names:
        value = limits.get(name)
        if not (isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= threading.TIMEOUT_MAX):
            raise ValueError(f"'time_limits.{name}' must be a positive number of seconds; there is no default")


def launch_script(recipe):
    """The actual shell script, independent of scheduling hints."""
    return "\n".join([*(recipe.get("setup") or []), recipe["start"]])


class JsonLinesProcess:
    """One running program; `what` names it in errors ("the model process")."""

    what = "the process"
    _decode_hello = staticmethod(json.loads)

    def __init__(self, recipe, start_up_limit, stderr_path, redact=None, env=None, on_spawn=None):
        """`redact` blanks secret values in each line of standard error before it is kept;
        `env` is its environment variables (default: the testbed's own)."""
        script = launch_script(recipe)
        self.stderr_path = stderr_path
        self._redact = redact or (lambda text: text)
        self._process = subprocess.Popen(
            ["/bin/sh", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True, env=env,
        )
        self._lines = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        self._stderr_keeper = threading.Thread(target=self._keep_stderr, daemon=True)
        self._stderr_keeper.start()
        if on_spawn:
            on_spawn(self)
        try:
            self.hello = self._ask({"kind": "hello"}, start_up_limit, "start-up")
        except ProcessFailure as failure:
            raise StartupFailure(f"{self.what} did not start: {failure}") from None

    def _read(self):
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)  # end of output

    def _keep_stderr(self):
        with open(self.stderr_path, "a", encoding="utf-8") as kept:
            for line in self._process.stderr:
                kept.write(self._redact(line))
                kept.flush()

    def _ask(self, message, limit, which, stated=None):
        """Send one message and wait up to `limit` seconds for its answer.

        A late answer is reported as over its `which` limit of `stated` seconds (default: `limit`)."""
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except OSError:  # it has already gone; its exit is reported below
            pass
        try:
            line = self._lines.get(timeout=max(limit, 0))
        except queue.Empty:
            self._kill()
            raise ProcessFailure(
                f"no answer to '{message['kind']}' within its {which} limit of {limit if stated is None else stated} s"
                f"{self._stderr_tail()}"
            ) from None
        if line is None:
            self._kill()
            raise ProcessFailure(f"{self.what} ended (exit code {self._process.returncode}) instead of "
                                 f"answering '{message['kind']}'{self._stderr_tail()}")
        try:
            answer = self._decode_hello(line) if message["kind"] == "hello" else json.loads(line)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            self._kill()
            quoted = self._redact(line)[:200]  # blanked before the cut, so no part of a secret value is quoted
            raise ProcessFailure(f"its answer to '{message['kind']}' is not a JSON object: {quoted!r} "
                                 f"(standard output carries only the protocol){self._stderr_tail()}")
        return answer

    def _stderr_tail(self):
        try:
            with open(self.stderr_path, "rb") as handle:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - STDERR_TAIL))
                tail = handle.read().decode(errors="replace").strip()
        except OSError:
            return ""
        return f"; the end of its standard error:\n{tail}" if tail else "; it wrote nothing to standard error"

    def _kill(self):
        if self._process.poll() is None:
            try:
                os.killpg(self._process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):  # it ended meanwhile (macOS: EPERM for a zombie group)
                pass
        self._process.wait()
        self._stderr_keeper.join(timeout=2)  # everything it wrote is kept before its end is quoted

    def close(self):
        process = self._process
        if process.poll() is None:
            try:
                process.stdin.write(json.dumps({"kind": "close"}) + "\n")
                process.stdin.close()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._kill()
        for thread, stream in ((self._reader, process.stdout), (self._stderr_keeper, process.stderr)):
            thread.join(timeout=2)
            if not thread.is_alive():
                stream.close()


class RunProcesses:
    """The model and environment processes of one run, each keeping its standard error in a
    folder of the run folder (`model-process/`, `environment-process/`).

    A process is started once and kept for the next scenarios, which reset it, until
    `close_all` (the runtime closes them after the baseline run, so the baseline's are its own).
    """

    FOLDERS = {"model": "model-process", "reference": "model-process", "environment": "environment-process"}

    def __init__(self, folder=None, redact=None):
        """Without a `folder`, standard error is kept in a temporary one until `finish`."""
        self._temporary = None
        self.root = Path(folder) if folder is not None else None
        self._redact = redact
        self._started = 0
        self._starting = None  # process waiting for its hello
        self._running = {}  # (role, record) -> running process
        self.environment = None  # what the first environment process to start declared in its hello
        self.stopped = False  # the run was cancelled: no process starts any more
        self._stopping = threading.Lock()  # stop_all and a process just started never miss each other

    def _on_spawn(self, process):
        with self._stopping:
            if not self.stopped:
                self._starting = process
                return
        process._kill()
        raise ProcessFailure("the run was cancelled while the process was starting")

    def get(self, spec, scenario, role, start):
        """The running process for this record, started with `start(spec, stderr_path, redact, on_spawn=...)` if there is none."""
        key = (role, json.dumps(spec, sort_keys=True))
        if self.stopped:
            raise ProcessFailure("the run was cancelled by the user: no process starts any more")
        if key not in self._running:
            if self.root is None:
                self._temporary = tempfile.TemporaryDirectory()
                self.root = Path(self._temporary.name)
            folder = self.root / self.FOLDERS[role]
            folder.mkdir(parents=True, exist_ok=True)
            self._started += 1
            name = re.sub(r"[^A-Za-z0-9._-]", "-", scenario)
            try:
                started = start(spec, folder / f"{self._started:02d}-{name}.stderr.log", self._redact,
                                on_spawn=self._on_spawn)
            except StartupFailure as error:
                raise StartupFailure(str(error), role) from None
            finally:
                with self._stopping:
                    self._starting = None
            if role == "environment" and self.environment is None:
                self.environment = started.declaration()
            with self._stopping:
                if not self.stopped:
                    self._running[key] = started
            if key not in self._running:  # cancelled while it was starting: it never runs a step
                started._kill()
                raise ProcessFailure("the run was cancelled by the user while the process was starting")
        return _Kept(self, key)

    def stop_all(self):
        """The user cancelled the run: kill every running process now (from another thread) and start none after.
        A scenario waiting on one hears that it ended."""
        with self._stopping:
            self.stopped = True
            running = list(self._running.values())
            if self._starting is not None:
                running.append(self._starting)
        for process in running:
            process._kill()

    def close_all(self):
        for process in self._running.values():
            process.close()
        self._running.clear()

    def finish(self):
        """Close every process, and remove the temporary folder if there is one."""
        self.close_all()
        if self._temporary is not None:
            self._temporary.cleanup()


class _Kept:
    """A run's process as one scenario sees it: closing it keeps it for the next scenario.

    A process that breaks is closed and forgotten, so the next scenario starts a new one."""

    def __init__(self, processes, key):
        self._processes, self._key = processes, key

    def _process(self):
        return self._processes._running[self._key]

    def __getattr__(self, name):
        value = getattr(self._process(), name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            process = self._process()
            try:
                return value(*args, **kwargs)
            except ProcessFailure:
                process.close()
                del self._processes._running[self._key]
                raise

        return call

    def close(self):
        pass

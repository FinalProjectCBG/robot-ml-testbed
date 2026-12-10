"""The model under test as a model process (ADR 0006).

A model record with a `launch_recipe` names a model that runs as its own program:

    {"path": "models/bc_policy.npz",            # what is hashed: the model's identity
     "launch_recipe": {"setup": ["module load cuda"],   # shell lines run first (optional)
                       "start": "python model_wrapper.py my_model.py",
                       "resources": {...}},              # for a scheduler (optional)
     "time_limits": {"start_up": 60, "step": 2}}        # seconds; required, no defaults

The testbed starts it with the setup lines and the start command in one shell, and the two
exchange one JSON object per line over its standard input and output: `hello` (answered
when the model is ready), `reset`, `observe` (observation in, action out) and `close`.
What the model prints to standard error is kept in a file.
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

KIND = "model-process"
RECORD_FIELDS = ("path", "launch_recipe", "time_limits", "source", "revision")
RECIPE_FIELDS = ("setup", "start", "resources")
TIME_LIMITS = ("start_up", "step")
STDERR_TAIL = 2000  # characters of standard error quoted when a model process fails


class ModelProcessFailure(Exception):
    """The model process broke: it crashed, or did not answer within a time limit."""


class StartupFailure(ModelProcessFailure):
    """The model process never became ready: the run stops before any further scenario."""


def is_model_process(spec):
    return isinstance(spec, dict) and "launch_recipe" in spec


def uses_model_process(config):
    """Whether a scenario configuration runs a model process (as the model or its reference)."""
    return is_model_process(config.get("dut")) or is_model_process((config.get("reference") or {}).get("dut"))


def check_process_spec(spec):
    """Raise ValueError if a model-process record is incomplete."""
    unknown = set(spec) - set(RECORD_FIELDS)
    if unknown:
        raise ValueError(f"a model process's record has unknown fields: {', '.join(sorted(unknown))}")
    if not (isinstance(spec.get("path"), str) and os.path.exists(spec["path"])):
        raise ValueError(f"model file not found: '{spec.get('path')}'")
    recipe = spec["launch_recipe"]
    if not isinstance(recipe, dict) or set(recipe) - set(RECIPE_FIELDS):
        raise ValueError(f"'launch_recipe' must be an object with {', '.join(RECIPE_FIELDS)}")
    if not (isinstance(recipe.get("start"), str) and recipe["start"].strip()):
        raise ValueError("'launch_recipe.start' must be the command that starts the model")
    limits = spec.get("time_limits")
    if not isinstance(limits, dict):
        raise ValueError(f"a model process needs 'time_limits' with {' and '.join(TIME_LIMITS)} (seconds); "
                         "there are no defaults")
    unknown = set(limits) - set(TIME_LIMITS)
    if unknown:
        raise ValueError(f"'time_limits' has unknown fields: {', '.join(sorted(unknown))}")
    for name in TIME_LIMITS:
        value = limits.get(name)
        if not (isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0):
            raise ValueError(f"'time_limits.{name}' must be a positive number of seconds; there is no default")


class ModelProcesses:
    """The model processes of one run, each keeping its standard error in `folder`/model-process/.

    A process is started once and kept for the next scenarios, which reset it, until
    `close_all` (the runtime closes them after the baseline run, so the baseline's is its own).
    """

    def __init__(self, folder=None, redact=None):
        """Without a `folder`, standard error is kept in a temporary one until `finish`."""
        self._temporary = None
        self.folder = Path(folder) / "model-process" if folder is not None else None
        self._redact = redact
        self._started = 0
        self._running = {}  # (role, model record) -> ModelProcess

    def get(self, spec, scenario, role="model"):
        """The running process for this model record, started if there is none."""
        key = (role, json.dumps(spec, sort_keys=True))
        if key not in self._running:
            if self.folder is None:
                self._temporary = tempfile.TemporaryDirectory()
                self.folder = Path(self._temporary.name) / "model-process"
            self.folder.mkdir(parents=True, exist_ok=True)
            self._started += 1
            name = re.sub(r"[^A-Za-z0-9._-]", "-", scenario)
            self._running[key] = ModelProcess(spec, self.folder / f"{self._started:02d}-{name}.stderr.log", self._redact)
        return _Kept(self, key)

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
    """A run's model process as one scenario sees it: closing it keeps it for the next scenario.

    A process that breaks is closed and forgotten, so the next scenario starts a new one."""

    def __init__(self, processes, key):
        self._processes, self._key = processes, key

    def _call(self, method, *args):
        process = self._processes._running[self._key]
        try:
            return getattr(process, method)(*args)
        except ModelProcessFailure:
            process.close()
            del self._processes._running[self._key]
            raise

    def reset(self):
        self._call("reset")

    def act(self, observation):
        return self._call("act", observation)

    def close(self):
        pass


class ModelProcess:
    """One running model process, used like an in-process model: reset(), act(), close()."""

    def __init__(self, spec, stderr_path, redact=None):
        """`redact` blanks secret values in each line of standard error before it is kept."""
        recipe = spec["launch_recipe"]
        script = "\n".join([*recipe.get("setup", []), recipe["start"]])
        self.limits = spec["time_limits"]
        self.stderr_path = stderr_path
        self._redact = redact or (lambda text: text)
        self._process = subprocess.Popen(
            ["/bin/sh", "-c", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", bufsize=1, start_new_session=True,
        )
        self._lines = queue.Queue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()
        self._stderr_keeper = threading.Thread(target=self._keep_stderr, daemon=True)
        self._stderr_keeper.start()
        try:
            self._ask({"kind": "hello"}, self.limits["start_up"], "start-up")
        except ModelProcessFailure as failure:
            raise StartupFailure(f"the model process did not start: {failure}") from None

    def _read(self):
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put(None)  # end of output

    def _keep_stderr(self):
        with open(self.stderr_path, "a", encoding="utf-8") as kept:
            for line in self._process.stderr:
                kept.write(self._redact(line))
                kept.flush()

    def _ask(self, message, limit, which):
        try:
            self._process.stdin.write(json.dumps(message) + "\n")
            self._process.stdin.flush()
        except OSError:  # it has already gone; its exit is reported below
            pass
        try:
            line = self._lines.get(timeout=limit)
        except queue.Empty:
            self._kill()
            raise ModelProcessFailure(
                f"no answer to '{message['kind']}' within its {which} limit of {limit} s{self._stderr_tail()}"
            ) from None
        if line is None:
            self._kill()
            raise ModelProcessFailure(f"the model process ended (exit code {self._process.returncode}) instead of "
                                      f"answering '{message['kind']}'{self._stderr_tail()}")
        try:
            answer = json.loads(line)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            self._kill()
            raise ModelProcessFailure(f"its answer to '{message['kind']}' is not a JSON object: {line[:200]!r} "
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

    def reset(self):
        self._ask({"kind": "reset"}, self.limits["step"], "step")

    def act(self, observation):
        return self._ask({"kind": "observe", "observation": observation}, self.limits["step"], "step")["action"]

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

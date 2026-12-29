"""The job of a run on a remote machine. This module runs THERE, with the machine's named Python.

The testbed on the user's computer (testbed/remote_runs.py) writes a run folder inside the
model's output folder and calls this module over short SSH calls, never one held open:

    python -m testbed.remote_job submit  <run folder>   # stdin: {"env": secrets, "sbatch": [options] or null}
    python -m testbed.remote_job poll    <run folder>   # stdin: {"offsets": {step log: bytes already read}}
    python -m testbed.remote_job collect <run folder>   # the results, the model's hash, the files left there
    python -m testbed.remote_job cancel  <run folder>
    python -m testbed.remote_job report  <run folder>   # stdin: the finished report, kept as report.json

`submit` hands the job to Slurm (`sbatch`, which passes its environment on to the job) or, with
no scheduler, starts it in the background in a session of its own; either way the secrets
reach the job only through its environment, never a file. The job itself (`run`) hashes the
model in place (cached by path, size and modification time), runs the scenarios with the
model and environment processes there, and writes, in the run folder:

    job.json, job.sh           its input, without secrets, and the script that starts it
    simulator/                 its input too: the folder of the added simulator the request names, if it names one
    status.json, stages.jsonl  the stage it is at ("starting", "scenario" n of N, "done"), and every one so far
    model.json                 the model's fingerprint and hash
    environment.json           the capabilities and optional simulator details from the first hello
    runs/NN-name/trace.jsonl   each scenario's step log, written as it runs
    runs/NN-name/result.json   each scenario's result, once it has one
    model-process/ ...         what the model and environment processes wrote to standard error
    job.out, job.err           the job's own output
"""
import dataclasses
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_POLL_BYTES = 1 << 20  # of each step log, per poll
DONE, FAILED = "done", "failed"
ALIVE = {"PENDING", "RUNNING", "CONFIGURING", "COMPLETING", "REQUEUED", "RESIZING", "SUSPENDED", "STAGE_OUT"}


def _write_json(path, data):
    path = Path(path)
    # A child can leave links in its working folder. Create a fresh file and replace the name atomically.
    with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temporary:
        json.dump(data, temporary)
    os.replace(temporary.name, path)


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _json_or_none(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


def _stage(folder, data):
    """The job's stage now (status.json), also added to its history (stages.jsonl), so no poll misses one."""
    _write_json(folder / "status.json", data)
    with open(folder / "stages.jsonl", "a") as history:
        history.write(json.dumps(data) + "\n")


def step_log_folder(index, name):
    return f"runs/{index:02d}-{re.sub(r'[^A-Za-z0-9._-]', '-', str(name)).lstrip('.') or 'scenario'}"


class _StreamedTrace(list):
    """A scenario's step log that is also written to its file as each step is added (for the live view)."""

    def __init__(self, path, redact):
        super().__init__()
        self._handle = open(path, "a", encoding="utf-8")
        self._redact = redact

    def append(self, step):
        super().append(step)
        from .request import _json_safe

        self._handle.write(json.dumps(_json_safe(self._redact(step)), allow_nan=False) + "\n")
        self._handle.flush()

    def close(self):
        self._handle.close()


def model_hash(path):
    """The model's fingerprint and hash, from the cache when its fingerprint matches (remote_read.CACHE_KEY).

    A new hash is cached; "changed" says a hash was cached for this path but the model changed since."""
    from .adapters import content_sha256
    from .remote_read import CACHE_KEY, HASH_CACHE, known_hash, read_hash_cache

    found = known_hash(path)
    if found["sha256"] is not None:
        return dict(found, cached=True)
    found["sha256"] = content_sha256(found["path"])
    cache = read_hash_cache()
    cache[found["path"]] = dict({key: found[key] for key in CACHE_KEY}, sha256=found["sha256"])
    cache_file = Path(os.path.expanduser(HASH_CACHE))
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = cache_file.with_name(f"{cache_file.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(cache))
    os.replace(temporary, cache_file)
    return dict(found, cached=False)


def _hear_environment(folder, configs, needs, secrets):
    """Return the picker's declaration and the indices of scenarios this simulator can run."""
    from .environment_process import environment_declaration
    from .processes import StartupFailure

    try:
        declaration = environment_declaration(configs[0]["environment_process"], secrets)
    except StartupFailure as failure:  # its text is already blanked of secret values
        for index, config in enumerate(configs):
            log = folder / step_log_folder(index, config["name"])
            log.mkdir(parents=True, exist_ok=True)
            _write_json(log / "result.json", {"error": str(failure), "startup_role": failure.role})
        return None, []
    available = set(declaration["capabilities"])
    if not set(needs) <= available:
        return declaration, []
    indices = [index for index, config in enumerate(configs)
               if set(config.get("required_capabilities", [])) <= available]
    return declaration, indices


def _has_environment_process(job):
    """Whether the job's scenarios (all of them) run in an environment process, whose declaration it writes at its end."""
    configs = job.get("configs") if isinstance(job, dict) else None
    return isinstance(configs, list) and any(isinstance(config, dict) and config.get("environment_process")
                                             for config in configs)


class _JobTerminated(BaseException):
    """Unwind every scenario and plugin handler, including those that isolate a plugin's SystemExit."""


def _terminate(number, frame):
    raise _JobTerminated(number)


def run(folder):
    """The job: hash the model, then run every scenario, writing step logs and results as they come."""
    from .environments import load_environments
    from .processes import ProcessFailure, StartupFailure
    from .request import load_model_types, why_model_missing
    from .runtimes import LocalRuntime
    from .secrets import Redactor

    folder = Path(folder)
    # Cancelled without a scheduler (SIGTERM to the job's process group): stop the way an error does, so the
    # model and environment processes, each in a session of its own, are stopped too.
    signal.signal(signal.SIGTERM, _terminate)
    job = _read_json(folder / "job.json")
    secrets = {name: os.environ[name] for name in job.get("secret_names", []) if name in os.environ}
    redact = Redactor(secrets)
    _stage(folder, {"stage": "starting"})
    try:
        if job.get("model_path"):
            from .remote_read import fingerprint, fingerprint_id

            path, expected = job["model_path"], job.get("expected_model")
            if expected and fingerprint_id(fingerprint(path)) != expected:
                raise ValueError("The approved model changed before its job started.")
            identity = model_hash(path)
            if expected and fingerprint_id(fingerprint(path)) != expected:
                raise ValueError("The approved model changed while it was being identified.")
            _write_json(folder / "model.json", identity)
        model_types = load_model_types(skip_broken=True)
        configs = job["configs"]
        indices = range(len(configs))
        declaration, runtime = None, LocalRuntime(None)
        runtime.environments = load_environments()
        if "environment_needs" in job:
            declaration, indices = _hear_environment(folder, configs, job["environment_needs"], secrets)
            configs = [configs[i] for i in indices]
        traces = {}

        def trace_for(index, config):
            # Progress counts runnable scenarios. File names retain the batch indices used by collect().
            log = folder / step_log_folder(indices[index], config["name"])
            log.mkdir(parents=True, exist_ok=True)
            _stage(folder, {"stage": "scenario", "number": index + 1, "of": len(configs),
                                                  "name": config["name"], "step_log": f"{log.relative_to(folder)}/trace.jsonl"})
            traces[index] = _StreamedTrace(log / "trace.jsonl", redact)
            return traces[index]

        def finished(index, config, outcome):
            traces[index].close()
            if isinstance(outcome, BaseException):
                error = str(outcome) if isinstance(outcome, ProcessFailure) else (
                    why_model_missing(config, model_types) or repr(outcome))
                result = {"error": redact(error)}
                if isinstance(outcome, StartupFailure):
                    result["startup_role"] = outcome.role
            else:
                result = {"record": redact(dataclasses.asdict(outcome))}
            _write_json(folder / step_log_folder(indices[index], config["name"]) / "result.json", result)

        try:
            if configs:
                runtime.run(configs, secrets, run_folder=folder, trace_for=trace_for, finished=finished)
        finally:
            # SIGTERM also unwinds LocalRuntime. Publish after its children stop writing in the run folder,
            # before either terminal stage lets a cancelled job's partial report be collected.
            if _has_environment_process(job):  # an added simulator's was not asked for before the run
                _write_json(folder / "environment.json",
                            declaration if "environment_needs" in job else runtime.environment)
    except BaseException as error:
        _stage(folder, {"stage": FAILED, "error": redact(repr(error))})
        raise
    _stage(folder, {"stage": DONE})


def submit(folder, order):
    """Start the job: through Slurm with `order["sbatch"]` options, else directly in the background."""
    folder = Path(folder)
    os.environ.update(order.get("env") or {})  # the secrets: the job inherits them, no file holds them
    script = str(folder / "job.sh")
    if order.get("sbatch") is not None:
        done = subprocess.run(["sbatch", "--parsable", *order["sbatch"], script], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            return {"error": (done.stderr.strip() or f"sbatch exited with {done.returncode}")[-2000:]}
        job = done.stdout.strip().split(";")[0]
        (folder / "job-id").write_text(job)
        return {"job": job}
    with open(folder / "job.out", "ab") as out, open(folder / "job.err", "ab") as err:
        process = subprocess.Popen(["sh", script], cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                   start_new_session=True, close_fds=True)
    (folder / "job-id").write_text(f"pid:{process.pid}")
    return {"pid": process.pid}


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:  # a finished child of nobody here may linger as a zombie: it is not running
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return not state.startswith("Z")
    except OSError:
        return True


def job_state(folder):
    """{"state": PENDING, RUNNING or "gone", and Slurm's reason, start estimate or final state when it gives them}."""
    job = (Path(folder) / "job-id").read_text().strip() if (Path(folder) / "job-id").exists() else ""
    if job.startswith("pid:"):
        return {"state": "RUNNING" if _alive(int(job[4:])) else "gone"}
    if not job:
        return {"state": "gone"}
    try:
        asked = subprocess.run(["squeue", "-h", "-j", job, "-o", "%T|%r|%S"], capture_output=True, text=True)
    except OSError as error:
        return {"state": "unknown", "detail": str(error)}
    if asked.returncode != 0:  # e.g. the controller timed out: it says nothing about the job
        return {"state": "unknown", "detail": (asked.stderr.strip() or f"squeue exited with {asked.returncode}")[-500:]}
    line = next((l for l in asked.stdout.splitlines() if l.strip()), "")
    if not line:
        state = {"state": "gone"}
        try:  # how it ended, if Slurm's accounting keeps it
            ended = subprocess.run(["sacct", "-j", job, "-n", "-X", "-P", "-o", "State,ExitCode"],
                                   capture_output=True, text=True).stdout.split()
            if ended:
                final = ended[0].split("|")[0].split()[0]
                if final in ALIVE:  # not in squeue's answer, but Slurm still has it: not gone
                    return {"state": final}
                state["final"] = final
        except (OSError, IndexError):
            pass
        return state
    state, reason, start = (line.strip().split("|") + ["", ""])[:3]
    answer = {"state": state}
    if reason and reason not in ("None", "(null)"):
        answer["reason"] = reason
    if start and start not in ("N/A", "Unknown"):
        answer["start"] = start
    return answer


def poll(folder, offsets, stages_from=0):
    """The job's state (asked first, so a job that ends meanwhile has its status written), its stage, the
    stages it went through since the first `stages_from`, the new part of each step log, and the size of each."""
    folder = Path(folder)
    answer = {"job": job_state(folder), "status": _read_json(folder / "status.json")}
    try:
        text = (folder / "stages.jsonl").read_text(errors="replace")
    except OSError:
        text = ""
    lines = text[:text.rfind("\n") + 1].splitlines()  # whole lines only: the job may be writing the last one
    # A line that is not a JSON object (the model, working in the run folder, can write there) is skipped;
    # "stages_to" counts every line read, so the next poll starts after it.
    answer["stages"] = [entry for entry in map(_json_or_none, lines[stages_from:]) if isinstance(entry, dict)]
    answer["stages_to"] = len(lines)
    logs, sizes = {}, {}
    for log in sorted(folder.glob("runs/*/trace.jsonl")):
        relative = log.relative_to(folder).as_posix()
        start = int(offsets.get(relative, 0))
        try:
            sizes[relative] = log.stat().st_size  # how far the copy back goes once the job has ended
        except OSError:
            continue
        with open(log, "rb") as handle:
            handle.seek(start)
            chunk = handle.read(MAX_POLL_BYTES)
        end = chunk.rfind(b"\n") + 1  # whole lines only
        if not end and len(chunk) == MAX_POLL_BYTES:  # a line longer than MAX_POLL_BYTES: sent in pieces, which
            end = _whole_characters(chunk)  # the testbed joins (never more than MAX_POLL_BYTES in one poll)
        if end:
            logs[relative] = {"from": start, "to": start + end, "text": chunk[:end].decode(errors="replace")}
    answer["logs"], answer["sizes"] = logs, sizes
    return answer


def _whole_characters(chunk):
    """How much of `chunk` ends on a whole UTF-8 character: a piece of a long line never splits one."""
    lead = len(chunk) - 1
    while lead > 0 and len(chunk) - lead < 4 and chunk[lead] & 0xC0 == 0x80:  # back over continuation bytes
        lead -= 1
    first = chunk[lead]
    size = 1 if first < 0x80 else 2 if first >> 5 == 0b110 else 3 if first >> 4 == 0b1110 else 4 if first >> 3 == 0b11110 else 1
    return len(chunk) if lead + size <= len(chunk) else lead


KEPT = {"job.json", "status.json", "stages.jsonl", "model.json", "environment.json"}  # read by the testbed; the rest is listed with its size


def collect(folder, count, names, sent):
    """Each scenario's result (None if it has none), the model's hash, and the files that stay on the machine, but for
    those that were `sent` (their paths in the folder)."""
    from .environment_process import decode_environment_declaration

    folder = Path(folder)
    try:
        environment = decode_environment_declaration((folder / "environment.json").read_text())
    except (OSError, ValueError, RecursionError):
        environment = None
    results = [_read_json(folder / step_log_folder(index, names[index]) / "result.json") for index in range(count)]
    files = []
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        relative = path.relative_to(folder).as_posix()
        if relative in KEPT or relative in sent or relative.endswith(("/trace.jsonl", "/result.json", ".tmp")):
            continue
        files.append({"path": str(path), "size": path.stat().st_size})
    return {"results": results, "model": _read_json(folder / "model.json"),
            "environment": environment, "files": files,
            "err_tail": _tail(folder / "job.err")}


def _tail(path, size=2000):
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - size))
            return handle.read().decode(errors="replace").strip()
    except OSError:
        return ""


def cancel(folder):
    folder = Path(folder)
    job = (folder / "job-id").read_text().strip()
    if job.startswith("pid:"):
        try:
            os.killpg(int(job[4:]), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            return {"cancelled": job}
    else:
        done = subprocess.run(["scancel", job], capture_output=True, text=True)
        if done.returncode:
            return {"cancelled": job, "error": done.stderr.strip()}

    # Both cancellation commands can return before the job finishes closing its processes.
    # A queued job has no declaration. Bound the wait in case the scheduler killed the job outright.
    if _has_environment_process(_read_json(folder / "job.json")):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            status = _read_json(folder / "status.json")
            if not isinstance(status, dict) or status.get("stage") != "scenario":
                break
            time.sleep(0.05)
    return {"cancelled": job}


def main(argv=None):
    command, folder = (argv or sys.argv[1:])[:2]
    if command == "run":
        try:
            run(folder)
        except _JobTerminated as signal_exit:
            raise SystemExit(128 + signal_exit.args[0]) from None
        return
    order = json.load(sys.stdin) if command in ("submit", "poll", "collect", "report") else {}
    if command == "submit":
        answer = submit(folder, order)
    elif command == "poll":
        answer = poll(folder, order.get("offsets") or {}, int(order.get("stages_from") or 0))
    elif command == "collect":
        answer = collect(folder, order["count"], order["names"], set(order["sent"]))
    elif command == "cancel":
        answer = cancel(folder)
    elif command == "report":
        (Path(folder) / "report.json").write_text(json.dumps(order, indent=2) + "\n")
        answer = {"kept": str(Path(folder) / "report.json")}
    else:
        raise SystemExit(f"unknown command {command!r}")
    sys.stdout.write(json.dumps(answer) + "\n")


if __name__ == "__main__":
    main()

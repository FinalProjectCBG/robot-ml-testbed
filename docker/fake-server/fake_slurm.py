#!/usr/bin/python3
"""Fake Slurm for the fake remote machine: sbatch, squeue, scancel and sacct, enough for the testbed's Slurm path.

In the image, /usr/local/bin/sbatch (and the others) link to this file, which picks the command from the name it was
called by; here it can also be run as `python fake_slurm.py sbatch ...`. It is not Slurm: one machine, no
partitions, no accounting database. What it does:

- `sbatch [--parsable] [--key=value ...] script` records the job (PENDING) in the state folder and starts a keeper in
  a session of its own. The keeper holds the job PENDING (reason "Priority") until the state folder's `queue_seconds`
  (read again as it waits) have passed since it was submitted, then runs the script with `sh`, in `--chdir`, writing to `--output` and `--error`, with sbatch's own environment
  (as `--export=ALL`, so secrets reach the job only through it); it stops the job at `--time` (TIMEOUT) and records
  how it ended: COMPLETED, FAILED with its exit code, or CANCELLED.
- `squeue [-h] [-j job] [-o format]`: the jobs not ended (%i %j %T %r %S %M %u); an ended job is not listed.
- `scancel job`: CANCELLED, and the job's whole process group is stopped.
- `sacct -j job [-n] [-X] [-P] [-o State,ExitCode,...]`: how a job is, or how it ended.

The state folder is $FAKE_SLURM_STATE, else /var/lib/fake-slurm: one <job>.json per job, `next-id`, `queue_seconds`.
Nothing in it holds the job's environment.
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import time

STATE = os.environ.get("FAKE_SLURM_STATE", "/var/lib/fake-slurm")
COMMANDS = ("sbatch", "squeue", "scancel", "sacct")
FIRST_ID = 1001
ENDED = ("COMPLETED", "FAILED", "CANCELLED", "TIMEOUT")


def _path(job):
    return os.path.join(STATE, f"{job}.json")


def read(job):
    try:
        with open(_path(job)) as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _put(job, state):
    """Write a job's state (the caller holds the lock)."""
    temporary = _path(job) + ".tmp"
    with open(temporary, "w") as handle:
        json.dump(state, handle)
    os.replace(temporary, _path(job))
    return state


def write(job, **changes):
    with _locked():
        return _put(job, dict(read(job) or {}, **changes))


def end(job, final, exit_code, only_from=("PENDING", "RUNNING")):
    """Record how a job ended, unless it ended already (e.g. it was cancelled meanwhile). Returns its state before."""
    with _locked():
        state = read(job) or {}
        if state.get("state") in only_from:
            _put(job, dict(state, state=final, exit_code=exit_code, ended=time.time()))
        return state


class _locked:
    """The state folder's lock: one change at a time."""

    def __enter__(self):
        self.handle = open(os.path.join(STATE, ".lock"), "a")
        fcntl.flock(self.handle, fcntl.LOCK_EX)

    def __exit__(self, *_):
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def setting(name, default):
    try:
        with open(os.path.join(STATE, name)) as handle:
            return float(handle.read().strip() or default)
    except (OSError, ValueError):
        return default


def wall_seconds(text):
    """Slurm's --time: minutes, minutes:seconds, hours:minutes:seconds, days-hours[:minutes[:seconds]]."""
    days = 0
    if "-" in text:
        day, text = text.split("-", 1)
        days = int(day)
        parts = [int(p) for p in text.split(":")] + [0, 0]
        return days * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]
    parts = [int(p) for p in text.split(":")]
    if len(parts) == 1:
        return parts[0] * 60
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]


def iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(seconds))


def sbatch(args):
    options, script, parsable = {}, None, False
    for arg in args:
        if arg == "--parsable":
            parsable = True
        elif arg.startswith("--") and "=" in arg:
            key, value = arg[2:].split("=", 1)
            options[key] = value
        elif script is None and not arg.startswith("-"):
            script = arg
    if script is None or not os.path.isfile(script):
        sys.stderr.write(f"sbatch: error: Unable to open file {script}\n")
        return 1
    with _locked():
        try:
            with open(os.path.join(STATE, "next-id")) as handle:
                job = int(handle.read().strip())
        except (OSError, ValueError):
            job = FIRST_ID
        with open(os.path.join(STATE, "next-id"), "w") as handle:
            handle.write(str(job + 1))
    job = str(job)
    now = time.time()
    write(job, state="PENDING", name=options.get("job-name", os.path.basename(script)), options=options,
          script=os.path.abspath(script), submitted=now,
          user=os.environ.get("USER") or str(os.getuid()))
    keeper = subprocess.Popen([sys.executable, os.path.realpath(__file__), "keep", job], start_new_session=True,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              close_fds=True)  # with sbatch's environment: the job gets it
    write(job, keeper=keeper.pid)
    print(job if parsable else f"Submitted batch job {job}")
    return 0


def keep(job):
    """The job's life: queued, then run, then how it ended. A job it cannot start (no --chdir folder, an --output it
    cannot open, a --time it cannot read) ends FAILED, never PENDING for ever."""
    try:
        return _keep(job)
    except Exception as error:  # noqa: BLE001
        end(job, "FAILED", "1:0")
        with open(os.path.join(STATE, f"{job}.keeper-error"), "w") as handle:
            handle.write(f"{type(error).__name__}: {error}\n")
        return 1


def _keep(job):
    state = read(job)
    while time.time() < _start(state):  # queue_seconds is read again as it waits: 0 releases a waiting job
        if read(job)["state"] != "PENDING":
            return 0
        time.sleep(0.05)
    options = state["options"]
    limit = wall_seconds(options["time"]) if options.get("time") else None
    chdir = options.get("chdir") or os.path.dirname(state["script"])
    with open(options.get("output", os.devnull), "ab") as out, open(options.get("error", os.devnull), "ab") as err:
        with _locked():
            if read(job)["state"] != "PENDING":  # cancelled meanwhile
                return 0
            run = subprocess.Popen(["sh", state["script"]], cwd=chdir, stdin=subprocess.DEVNULL, stdout=out,
                                   stderr=err, start_new_session=True)
            _put(job, dict(read(job), state="RUNNING", group=run.pid, started=time.time()))
    try:
        code = run.wait(timeout=limit)
    except subprocess.TimeoutExpired:
        _stop(run.pid)
        run.wait()
        end(job, "TIMEOUT", "0:15", only_from=("RUNNING",))
        return 0
    end(job, "COMPLETED" if code == 0 else "FAILED", f"{code}:0" if code >= 0 else f"0:{-code}",
        only_from=("RUNNING",))
    return 0


def _start(state):
    """When a waiting job starts: its submission time plus the state folder's queue_seconds as they are now."""
    return state["submitted"] + setting("queue_seconds", 0)


def _stop(group):
    try:
        os.killpg(group, signal.SIGTERM)
        time.sleep(0.5)
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _jobs():
    names = [name[:-5] for name in os.listdir(STATE) if name.endswith(".json")]
    return sorted((n for n in names if n.isdigit()), key=int)


def _elapsed(state):
    if "started" not in state:
        return "0:00"
    seconds = int((state.get("ended") or time.time()) - state["started"])
    return f"{seconds // 60}:{seconds % 60:02d}"


def _field(state, job, code):
    pending = state["state"] == "PENDING"
    return {
        "i": job, "j": state.get("name", ""), "T": state["state"], "t": state["state"][:2] if pending else "R",
        "r": "Priority" if pending else "None", "S": iso(_start(state)) if pending else iso(state.get("started", 0)),
        "M": _elapsed(state), "u": state.get("user", ""), "P": "debug", "D": "1", "R": "(Priority)" if pending else "fake-node",
    }.get(code, "")


def squeue(args):
    header = "-h" not in args and "--noheader" not in args
    jobs = [args[args.index("-j") + 1]] if "-j" in args else _jobs()
    fmt = args[args.index("-o") + 1] if "-o" in args else "%.8i %.9P %.20j %.8u %.2t %.10M %.6D %R"
    lines = []
    for job in jobs:
        state = read(job)
        if state is None or state["state"] in ENDED:
            continue
        line, i = "", 0
        while i < len(fmt):  # %[.width]code
            if fmt[i] == "%" and i + 1 < len(fmt):
                j = i + 1
                while j < len(fmt) and (fmt[j] == "." or fmt[j].isdigit()):
                    j += 1
                width = int(fmt[i + 1:j].lstrip(".") or 0)
                line += _field(state, job, fmt[j]).rjust(width)
                i = j + 1
            else:
                line += fmt[i]
                i += 1
        lines.append(line)
    if header and "-o" not in args:
        print("   JOBID PARTITION                 NAME     USER ST       TIME  NODES NODELIST(REASON)")
    for line in lines:
        print(line)
    return 0


def scancel(args):
    jobs = [arg for arg in args if not arg.startswith("-")]
    for job in jobs:
        state = read(job)
        if state is None:
            sys.stderr.write(f"scancel: error: Invalid job id {job}\n")
            return 1
        before = end(job, "CANCELLED", "0:15")  # in one locked step: a keeper starting it now sees it cancelled
        if before.get("state") == "RUNNING" and "group" in before:
            _stop(before["group"])
    return 0


def sacct(args):
    jobs = [args[args.index("-j") + 1]] if "-j" in args else _jobs()
    fields = (args[args.index("-o") + 1] if "-o" in args else "JobID,JobName,State,ExitCode").split(",")
    parsable = "-P" in args or "--parsable2" in args
    rows = []
    for job in jobs:
        state = read(job)
        if state is None:
            continue
        values = {"jobid": job, "jobname": state.get("name", ""), "state": state["state"],
                  "exitcode": state.get("exit_code", "0:0"), "elapsed": _elapsed(state)}
        rows.append([values.get(field.strip().lower(), "") for field in fields])
    if "-n" not in args and "--noheader" not in args:
        rows.insert(0, fields)
    for row in rows:
        print("|".join(row) if parsable else " ".join(value.ljust(12) for value in row).rstrip())
    return 0


def main(argv):
    called = os.path.basename(argv[0])
    command, args = (called, argv[1:]) if called in COMMANDS else (argv[1], argv[2:])
    os.makedirs(STATE, exist_ok=True)
    if command == "keep":
        return keep(args[0])
    return {"sbatch": sbatch, "squeue": squeue, "scancel": scancel, "sacct": sacct}[command](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Ticket 44: a request whose model lives on a remote machine runs there, through its scheduler and output folder.

Tests at the request seam. The remote machine is a fake `ssh` first on PATH (as in the ticket 25
and 42 tests): it runs the remote command here, with HOME set to a folder standing in for the
remote home and PATH set to a folder of fake remote tools. The fake Slurm tools (`sbatch`,
`squeue`, `scancel`, `sacct`) keep each job's state in files and run the job script in the
background, as a cluster would. The model is read in place: its path is on the "remote machine",
which here is this computer's file system.
"""
import json
import os
import shlex
import shutil
import sys
import textwrap
import time
from pathlib import Path

import pytest

from testbed import load_model_types, run_request, secrets
from testbed.machines import load_machines

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "testbed" / "model_wrapper.py"
BC_POLICY = ROOT / "models" / "bc_policy.npz"
FAKE = "sk-test-remote-0123456789abcdef"
POLL = 0.2  # seconds between polls of the run folder, so the tests run fast

FAKE_SSH = textwrap.dedent(
    """\
    import json, os, subprocess, sys
    args, host = sys.argv[1:], None
    while args:
        arg = args.pop(0)
        if arg == "--":
            host = args.pop(0)
            break
        if arg in ("-p", "-i", "-o", "-l", "-F"):
            args.pop(0)
            continue
        if not arg.startswith("-"):
            host = arg
            break
    with open(os.environ["FAKE_SSH_LOG"], "a") as log:
        log.write(json.dumps({"argv": sys.argv[1:], "host": host}) + "\\n")
    mode = json.loads(os.environ.get("FAKE_SSH_MODES") or "{}").get(host, "ok")
    if mode == "refuse":
        sys.stderr.write("ssh: connect to host " + host + " port 22: Connection refused\\n")
        sys.exit(255)
    # FAKE_REMOTE_TEST marks every process started on the fake machine, so a test's teardown finds them all
    env = {"HOME": os.environ["FAKE_SSH_HOME"], "PATH": os.environ["FAKE_REMOTE_PATH"],
           "FAKE_REMOTE_TEST": os.environ["FAKE_REMOTE_TEST"]}
    # Linux teardown checks the test folder before looking for the process marker.
    cwd = env["HOME"] if sys.platform.startswith("linux") else None
    sys.exit(subprocess.run(["sh", "-c", " ".join(args)], env=env, cwd=cwd).returncode)
    """
)

# One program for the four fake Slurm commands; the first argument says which. A job's state is
# kept in <state>/<id>.json; `sbatch` starts a keeper in the background that holds the job
# PENDING for as many seconds as the state folder's `queue` file says (read again as it waits, so a test can
# release the job by writing 0), runs it, and records how it ended.
FAKE_SLURM = textwrap.dedent(
    """\
    import json, os, signal, subprocess, sys, time
    STATE = sys.argv[1]
    command, args = sys.argv[2], sys.argv[3:]

    def path(job):
        return os.path.join(STATE, job + ".json")

    def read(job):
        try:
            with open(path(job)) as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    def write(job, **changes):
        state = dict(read(job) or {}, **changes)
        with open(path(job) + ".tmp", "w") as handle:
            json.dump(state, handle)
        os.replace(path(job) + ".tmp", path(job))

    def setting(name, default=""):
        try:
            with open(os.path.join(STATE, name)) as handle:
                return handle.read().strip()
        except OSError:
            return default

    if command == "sbatch":
        with open(os.path.join(STATE, "sbatch.log"), "a") as log:
            log.write(json.dumps(args) + "\\n")
        if setting("refuse"):
            sys.stderr.write("sbatch: error: " + setting("refuse") + "\\n")
            sys.exit(1)
        options = {}
        for arg in args[:-1]:
            if arg.startswith("--") and "=" in arg:
                key, value = arg[2:].split("=", 1)
                options[key] = value
        number = len([n for n in os.listdir(STATE) if n.endswith(".json")]) + 101
        job = str(number)
        write(job, state="PENDING", options=options, script=args[-1])
        keeper = subprocess.Popen([sys.executable, __file__, STATE, "keep", job], start_new_session=True,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        write(job, keeper=keeper.pid)
        print(job if "--parsable" in args else "Submitted batch job " + job)
    elif command == "keep":
        job = args[0]
        options = read(job)["options"]
        queued_at = time.time()
        while time.time() < queued_at + float(setting("queue", "0")):
            if read(job)["state"] != "PENDING":
                sys.exit(0)
            time.sleep(0.05)
        out = open(options.get("output", os.devnull), "a")
        err = open(options.get("error", os.devnull), "a")
        run = subprocess.Popen(["sh", read(job)["script"]], cwd=options.get("chdir"), stdin=subprocess.DEVNULL,
                               stdout=out, stderr=err, start_new_session=True)
        write(job, state="RUNNING", group=run.pid)
        kill_after = setting("kill_after")
        try:
            code = run.wait(timeout=float(kill_after) if kill_after else None)
        except subprocess.TimeoutExpired:
            os.killpg(run.pid, signal.SIGKILL)
            run.wait()
            write(job, state=setting("kill_as", "NODE_FAIL"))
            sys.exit(0)
        if read(job)["state"] == "RUNNING":
            write(job, state="COMPLETED" if code == 0 else "FAILED")
    elif command == "squeue":
        job = args[args.index("-j") + 1]
        state = read(job)
        if state and state["state"] in ("PENDING", "RUNNING"):
            fmt = args[args.index("-o") + 1]
            reason = "Priority" if state["state"] == "PENDING" else "None"
            start = setting("start", "N/A") if state["state"] == "PENDING" else "N/A"
            print(fmt.replace("%T", state["state"]).replace("%r", reason).replace("%S", start))
    elif command == "scancel":
        job = args[-1]
        state = read(job)
        with open(os.path.join(STATE, "scancel.log"), "a") as log:
            log.write(job + "\\n")
        if state and state["state"] in ("PENDING", "RUNNING"):
            write(job, state="CANCELLED")
            if "group" in state:
                os.killpg(state["group"], signal.SIGTERM)
    elif command == "sacct":
        job = args[args.index("-j") + 1]
        state = read(job)
        if state:
            print(state["state"] + "|0:9")
    """
)


@pytest.fixture(autouse=True)
def private_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "secrets" / ".env"))


class Remote:
    """The fake remote machine: its home, its tools, the ssh calls made, and its fake Slurm."""

    def __init__(self, tmp_path, monkeypatch):
        self.bin, self.home, self.tools = tmp_path / "bin", tmp_path / "remote-home", tmp_path / "remote-bin"
        self.slurm, self.log = tmp_path / "slurm-state", tmp_path / "ssh.jsonl"
        for folder in (self.bin, self.home, self.tools, self.slurm):
            folder.mkdir()
        (self.bin / "fake_ssh.py").write_text(FAKE_SSH)
        ssh = self.bin / "ssh"
        ssh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.bin / "fake_ssh.py"}" "$@"\n')
        ssh.chmod(0o755)
        (self.bin / "fake_slurm.py").write_text(FAKE_SLURM)
        self._monkeypatch = monkeypatch
        monkeypatch.setenv("PATH", f"{self.bin}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FAKE_SSH_HOME", str(self.home))
        monkeypatch.setenv("FAKE_SSH_LOG", str(self.log))
        monkeypatch.setenv("FAKE_REMOTE_PATH", f"{self.tools}{os.pathsep}/usr/bin{os.pathsep}/bin")
        monkeypatch.setenv("FAKE_REMOTE_TEST", str(tmp_path))

    def with_slurm(self, queue=0, start=None, kill_after=None, kill_as=None, refuse=None):
        """Put fake Slurm commands on the remote machine (so the survey would find a scheduler)."""
        for name in ("sbatch", "squeue", "scancel", "sacct"):
            tool = self.tools / name
            tool.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.bin / "fake_slurm.py"}" '
                            f'"{self.slurm}" {name} "$@"\n')
            tool.chmod(0o755)
        for name, value in (("queue", queue), ("start", start), ("kill_after", kill_after), ("kill_as", kill_as),
                            ("refuse", refuse)):
            if value is not None:
                (self.slurm / name).write_text(str(value))

    def release_queue(self):
        """Let a job held PENDING by with_slurm(queue=...) start now."""
        (self.slurm / "queue.new").write_text("0")  # in one move: a job that reads a half-written file would never start
        (self.slurm / "queue.new").replace(self.slurm / "queue")

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def sbatch_calls(self):
        log = self.slurm / "sbatch.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def jobs(self):
        return {p.stem: json.loads(p.read_text()) for p in self.slurm.glob("*.json")}

    def stop_everything(self, root):
        """After a test, however it ended (failed, interrupted): nothing it started on the fake machine is left
        running. Fake Slurm keepers are killed first (they start no job after that); each job, in a session of its
        own, gets SIGTERM, which it turns into stopping its model and environment processes; then whatever is still
        running from this test's folder `root` (jobs, model and environment programs, fake tools) is killed, and so
        is any process started on the fake machine (its environment has FAKE_REMOTE_TEST=`root`), even one a model
        detached into a session of its own with a command line that does not name `root`."""
        import signal
        import subprocess

        keepers, groups = [], []
        for state in self.jobs().values():
            keepers += [state["keeper"]] if isinstance(state.get("keeper"), int) else []
            groups += [state["group"]] if isinstance(state.get("group"), int) else []
        for job_id in Path(root).rglob("job-id"):
            text = job_id.read_text(errors="replace").strip()
            if text.startswith("pid:") and text[4:].isdigit():
                groups.append(int(text[4:]))
        _signal_groups(keepers, signal.SIGKILL)
        _signal_groups(groups, signal.SIGTERM)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and _signal_groups(groups, 0):
            time.sleep(0.05)
        _signal_groups(groups, signal.SIGKILL)
        def listed(*options):
            try:  # by its full path: a test may have left PATH without it
                return subprocess.run(["/bin/ps", *options, "-axo", "pid=,command="], capture_output=True,
                                      text=True).stdout.splitlines()
            except OSError:
                return []

        marker = f"FAKE_REMOTE_TEST={root}"
        if sys.platform.startswith("linux"):
            pids = _linux_test_pids(root, marker)
        else:
            found = [line for line in listed() if str(root) in line.strip().partition(" ")[2]]
            found += [line for line in listed("-E") if f" {marker} " in f" {line} "]
            pids = {int(pid) for line in found if (pid := line.strip().partition(" ")[0]).isdigit()}
        for pid in pids - {os.getpid()}:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def _linux_test_pids(root, marker):
    """Only inspect the environment of processes working inside this test's folder."""
    root = Path(root).resolve()
    entry = os.fsencode(marker)
    pids = set()
    for process in Path("/proc").glob("[0-9]*"):
        pid = int(process.name)
        try:
            if pid == os.getpid() or process.stat().st_uid != os.getuid():
                continue
            if not (process / "cwd").resolve(strict=True).is_relative_to(root):
                continue
            if entry in (process / "environ").read_bytes().split(b"\0"):
                pids.add(pid)
        except OSError:  # processes can exit or deny access during teardown
            continue
    return pids


def _signal_groups(groups, number):
    """Send `number` to each process group; returns those that were there."""
    there = []
    for group in groups:
        try:
            os.killpg(group, number)
            there.append(group)
        except (ProcessLookupError, PermissionError):
            pass
    return there


@pytest.fixture
def remote(tmp_path, monkeypatch):
    machine = Remote(tmp_path, monkeypatch)
    yield machine
    machine.stop_everything(tmp_path)


def registry(tmp_path, **entry):
    """The registered remote machines: one, 'lab-gpu', whose Python is this one (it has numpy)."""
    return load_machines({"machines": [dict({"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable},
                                            **entry)]})


def remote_model(output_folder, path=BC_POLICY, start_up=20, step=5, job_wall_time=None, machine="lab-gpu",
                 setup=None, start=None, resources=None, scenario=600):
    """bc_policy as a model process that lives on the remote machine and is read there in place."""
    limits = {"start_up": start_up, "step": step, "scenario": scenario}
    if job_wall_time is not None:
        limits["job_wall_time"] = job_wall_time
    recipe = {"setup": setup if setup is not None else [f"cd {shlex.quote(str(ROOT))}"],
              "start": start or f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} "
                                f"models/numpy_mlp_model.py {shlex.quote(str(path))}"}
    if resources is not None:
        recipe["resources"] = resources
    return {"path": str(path), "machine": machine, "output_folder": str(output_folder),
            "launch_recipe": recipe, "time_limits": limits}


def local_model(start_up=20, step=5, scenario=600):
    return {"path": str(BC_POLICY),
            "launch_recipe": {"setup": [f"cd {shlex.quote(str(ROOT))}"],
                              "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} "
                                       f"models/numpy_mlp_model.py {shlex.quote(str(BC_POLICY))}"},
            "time_limits": {"start_up": start_up, "step": step, "scenario": scenario}}


def on_machine(**options):
    return dict({"name": "ssh", "machine": "lab-gpu", "poll_interval": POLL}, **options)


def request(model, **extra):
    base = {
        "model": model,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": on_machine(),
        "scenarios": ["sensor-offset", "stuck-joint"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    base.update(extra)
    return base


def _approx(value):
    if isinstance(value, float):
        return pytest.approx(value, rel=1e-9, abs=1e-12)
    if isinstance(value, dict):
        return {key: _approx(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_approx(item) for item in value]
    return value


def without_dut(entries):
    entries = json.loads(json.dumps(entries))
    for entry in entries:
        if entry.get("metrics"):
            entry["metrics"].pop("dut")
    return entries


def run_folder(output_folder):
    [folder] = [p for p in Path(output_folder).iterdir() if p.is_dir()]
    return folder


def test_with_no_scheduler_a_remote_model_runs_directly_over_ssh_and_gives_the_same_report_as_a_local_run(
        remote, tmp_path):
    outputs = tmp_path / "remote-scratch" / "runs"

    local = run_request(request(local_model(), runtime="local"), output_dir=tmp_path / "local")
    remote_report = run_request(request(remote_model(outputs)), output_dir=tmp_path / "here",
                                machines=registry(tmp_path, scheduler="none"))

    assert remote_report["runtime"] == "ssh"
    assert remote_report["runtime_details"]["machine"] == "lab-gpu"
    assert remote_report["runtime_details"]["scheduler"] == "none"
    for key in ("summary", "resilience", "skipped"):
        assert remote_report[key] == _approx(local[key]), key
    assert without_dut([remote_report["baseline"]] + remote_report["scenarios"]) == _approx(
        without_dut([local["baseline"]] + local["scenarios"]))
    assert remote_report["model"]["sha256"] == local["model"]["sha256"]
    for entry in [remote_report["baseline"]] + remote_report["scenarios"]:  # step logs copied back
        assert (tmp_path / "here" / entry["step_log"]).read_text() == (tmp_path / "local" / entry["step_log"]).read_text()
    assert {call["host"] for call in remote.calls()} == {"lab-gpu"}


def test_a_remote_model_runs_though_its_types_own_code_does_not_load_on_its_machine(remote, tmp_path):
    """The model is a process of its own there, so the type's stand-in models aren't needed."""
    types = tmp_path / "model_types"
    shutil.copytree(ROOT / "model_types" / "control-policy", types / "control-policy")
    manifest = json.loads((types / "control-policy" / "manifest.json").read_text())
    manifest["loading"]["module"] = "models.py"
    (types / "control-policy" / "manifest.json").write_text(json.dumps(manifest))
    (types / "control-policy" / "models.py").write_text(
        f"if not __file__.startswith({str(types.resolve())!r}):\n    import a_package_that_is_only_here\n")

    report = run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"]),
                         model_types=load_model_types(types), machines=registry(tmp_path))

    assert (report["baseline"]["outcome"], report["scenarios"][0]["outcome"]) == ("pass", "fail"), report["baseline"]


def test_a_reference_model_whose_code_does_not_load_on_the_machine_gives_an_error_that_says_why(remote, tmp_path):
    types = tmp_path / "model_types"
    shutil.copytree(ROOT / "model_types" / "control-policy", types / "control-policy")
    manifest = json.loads((types / "control-policy" / "manifest.json").read_text())
    manifest["loading"]["module"] = "models.py"
    (types / "control-policy" / "manifest.json").write_text(json.dumps(manifest))
    (types / "control-policy" / "models.py").write_text(
        f"if not __file__.startswith({str(types.resolve())!r}):\n    import a_package_that_is_only_here\n"
        "from testbed.models import ObeyingStandIn\n\n\nclass Here(ObeyingStandIn):\n    pass\n\n\n"
        "MODELS = {'reference-here': Here}\n")
    poisoned = request(remote_model(tmp_path / "out"), scenarios=["poisoned-weights"],
                       reference={"model": "reference-here", "tolerance": 0.05})

    report = run_request(poisoned, model_types=load_model_types(types), machines=registry(tmp_path))

    assert report["baseline"]["outcome"] == "pass", report["baseline"]
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "error" and "a_package_that_is_only_here" in scenario["error"]


def model_program(tmp_path, source, name="model.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(source))
    return path


def wrapped(program):
    return f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} {shlex.quote(str(program))}"


def every_file_under(*folders):
    for folder in folders:
        for path in Path(folder).rglob("*"):
            if path.is_file():
                yield path


def test_each_run_writes_its_own_folder_and_secrets_reach_the_job_only_through_its_environment(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    program = model_program(tmp_path, f"""\
        import os, sys
        KEY = os.environ.get("FAKE_API_KEY")
        sys.stderr.write("loaded with key " + str(KEY) + "\\n")

        def act(observation):
            return [0.1, 0.0] if KEY == {FAKE!r} else [0.0, 0.0]
    """)
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, path=program, setup=[], start=wrapped(program))

    first = run_request(request(model, env_vars=["FAKE_API_KEY"], scenarios=["sensor-offset"]),
                        output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))
    run_request(request(model, env_vars=["FAKE_API_KEY"], scenarios=["sensor-offset"]),
                machines=registry(tmp_path, scheduler="none"))

    assert len([p for p in outputs.iterdir() if p.is_dir()]) == 2  # runs never overwrite each other
    folder = Path(first["runtime_details"]["run_folder"])
    assert folder.parent == outputs
    job = json.loads((folder / "job.json").read_text())
    assert job["configs"][0]["name"] == "baseline"
    assert (folder / "job.sh").is_file()
    assert (folder / "runs" / "00-baseline" / "trace.jsonl").is_file()
    assert json.loads((folder / "report.json").read_text())["summary"] == first["summary"]
    stderr = "".join(p.read_text() for p in (folder / "model-process").iterdir())
    assert "loaded with key [secret FAKE_API_KEY]" in stderr  # the model had it, and it was blanked
    steps = [json.loads(line) for line in (tmp_path / "here" / first["baseline"]["step_log"]).read_text().splitlines()]
    assert all(step["command"] == [0.1, 0.0] for step in steps if step.get("phase") == "model")
    for path in every_file_under(remote.home, outputs, tmp_path / "here"):
        assert FAKE not in path.read_text(errors="replace"), path
    for call in remote.calls():
        assert not any(FAKE in arg for arg in call["argv"])


def test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage(
        remote, tmp_path):
    remote.with_slurm(queue=60, start="2026-12-10T12:00:00")  # held in Slurm until the run has said it is queued
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, job_wall_time=5400, resources={"gpus": 1, "memory": "16G", "partition": "gpu"})
    heard = []

    def progress(kind, data):
        heard.append((kind, data))
        if data.get("stage") == "queued":
            remote.release_queue()

    report = run_request(request(model), output_dir=tmp_path / "here", machines=registry(tmp_path), progress=progress)

    assert report["runtime_details"]["scheduler"] == "slurm"  # found on the machine: its entry does not say
    [job] = remote.jobs().values()
    assert job["state"] == "COMPLETED"
    [sbatch] = remote.sbatch_calls()
    assert "--time=01:30:00" in sbatch and "--gres=gpu:1" in sbatch and "--mem=16G" in sbatch
    assert "--partition=gpu" in sbatch
    assert report["runtime_details"]["job"] == "101"
    stages = [data for kind, data in heard if kind == "stage"]
    names = [data["stage"] for data in stages]
    assert names[0] == "uploading"
    queued = stages[names.index("queued")]
    assert queued["job"] == "101" and queued["wait"]["start"] == "2026-12-10T12:00:00"
    assert names.index("queued") < names.index("scenario") < names.index("copying back") == len(names) - 1
    scenarios = [(data["number"], data["of"], data["name"]) for data in stages if data["stage"] == "scenario"]
    assert scenarios == [(1, 3, "baseline"), (2, 3, "sensor-offset"), (3, 3, "stuck-joint")]
    assert [e["outcome"] for e in [report["baseline"]] + report["scenarios"]] != ["error"] * 3


@pytest.mark.parametrize("entry", [{"scheduler": "slurm"}, {}])  # the entry's override, or found by looking
def test_a_request_on_a_machine_with_a_scheduler_is_invalid_without_a_job_wall_time(remote, tmp_path, entry):
    remote.with_slurm()
    outputs = tmp_path / "remote-scratch" / "runs"

    with pytest.raises(ValueError, match="job_wall_time"):
        run_request(request(remote_model(outputs)), machines=registry(tmp_path, **entry))

    assert not outputs.exists() and remote.sbatch_calls() == []


def test_without_a_scheduler_no_job_wall_time_is_needed_and_slurm_is_never_called(remote, tmp_path):
    remote.with_slurm()  # there, but the machine's entry says not to use it

    report = run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    assert remote.sbatch_calls() == []


@pytest.mark.parametrize("change, message", [
    (lambda r: r.update(runtime="local"), "ssh"),
    (lambda r: r.update(runtime=on_machine(machine="other-gpu")), "lab-gpu"),
    (lambda r: r["model"].pop("output_folder"), "output_folder"),
    (lambda r: r["model"].update(output_folder="runs"), "output_folder"),
    (lambda r: r["model"].update(path="models/policy.npz"), "absolute"),
    (lambda r: r["model"]["time_limits"].update(job_wall_time=0), "job_wall_time"),
    (lambda r: r.update(runtime=on_machine(host="lab-gpu")), "host"),
])
def test_a_remote_model_must_name_its_machine_output_folder_and_limits_correctly(remote, tmp_path, change, message):
    bad = request(remote_model(tmp_path / "out"))
    change(bad)

    with pytest.raises(ValueError, match=message):
        run_request(bad, machines=registry(tmp_path, scheduler="none"))
    assert remote.calls() == []


SLOW = """\
import time

def act(observation):
    time.sleep(0.02)
    return [0.0, 0.0]
"""


def test_a_slurm_job_that_is_killed_ends_the_run_with_an_error_outcome_that_says_why(remote, tmp_path):
    remote.with_slurm(kill_after=0.5, kill_as="NODE_FAIL")
    program = model_program(tmp_path, SLOW)
    started = time.monotonic()

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program),
                                              job_wall_time=600)),
                         machines=registry(tmp_path))

    assert time.monotonic() - started < 30
    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] == "error"
        assert "Slurm job 101 on lab-gpu ended as NODE_FAIL before the run finished" in entry["error"]


def test_a_direct_job_that_is_killed_ends_the_run_with_an_error_outcome_that_says_why(remote, tmp_path):
    program = model_program(tmp_path, """\
        import os, signal

        def act(observation):
            job = open("job-id").read()  # the model runs in the run folder; this kills its whole job
            os.killpg(int(job[len("pid:"):]), signal.SIGKILL)
    """)

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))),
                         machines=registry(tmp_path, scheduler="none"))

    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] == "error"
        assert "the job on lab-gpu" in entry["error"] and "ended before the run finished" in entry["error"]


@pytest.mark.parametrize("entry", [{}, {"scheduler": "none"}])
def test_cancel_run_cancels_the_job_and_the_scenarios_not_run_are_errors(remote, tmp_path, entry):
    import threading

    remote.with_slurm()
    # slow enough that the baseline cannot end before the cancel reaches it, however slow each short call is
    program = model_program(tmp_path, SLOW.replace("time.sleep(0.02)", "time.sleep(0.2)"))
    cancel = threading.Event()

    def progress(kind, data):
        if kind == "stage" and data["stage"] == "scenario":
            cancel.set()

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program),
                                              job_wall_time=600)),
                         machines=registry(tmp_path, **entry), progress=progress, cancel=cancel)

    for scenario in [report["baseline"]] + report["scenarios"]:
        assert scenario["outcome"] == "error"
        assert "cancelled by the user" in scenario["error"]
    if entry:  # no scheduler: the job's processes were stopped
        time.sleep(0.5)
        job = (run_folder(tmp_path / "out") / "job-id").read_text()
        with pytest.raises(ProcessLookupError):
            os.kill(int(job[len("pid:"):]), 0)
    else:
        assert (remote.slurm / "scancel.log").read_text().split() == ["101"]
        assert remote.jobs()["101"]["state"] == "CANCELLED"


def test_cancelling_a_run_with_no_scheduler_stops_its_model_process_too(remote, tmp_path):
    import threading

    pids = tmp_path / "model.pid"
    program = model_program(tmp_path, f"""\
        import os, time
        open({str(pids)!r}, "a").write(str(os.getpid()) + "\\n")

        def act(observation):
            time.sleep(30)  # busy: it does not notice its input closing
            return [0.0, 0.0]
    """)
    cancel = threading.Event()

    run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program), step=60)),
                machines=registry(tmp_path, scheduler="none"), cancel=cancel,
                progress=lambda kind, data: cancel.set() if data.get("stage") == "scenario" else None)

    deadline = time.monotonic() + 10
    alive = [int(pid) for pid in pids.read_text().split()]
    while alive and time.monotonic() < deadline:
        time.sleep(0.1)
        alive = [pid for pid in alive if _running(pid)]
    assert alive == []


def _running(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    import subprocess
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def hash_cache(remote):
    return remote.home / ".cache" / "robot-testbed" / "model-hashes.json"


def test_the_first_job_hashes_the_model_the_hash_is_cached_by_path_size_and_mtime_and_a_change_is_flagged(
        remote, tmp_path):
    import hashlib
    import shutil

    copy = tmp_path / "models" / "policy.npz"
    copy.parent.mkdir()
    shutil.copy(BC_POLICY, copy)
    real = hashlib.sha256(copy.read_bytes()).hexdigest()
    machines = registry(tmp_path, scheduler="none")
    one = lambda: run_request(request(remote_model(tmp_path / "out", path=copy), scenarios=["sensor-offset"]),
                              machines=machines)

    first = one()

    assert first["model"]["sha256"] == real
    assert first["model"]["fingerprint"]["size"] == copy.stat().st_size
    assert first["model"].get("verified") is not False
    cache = json.loads(hash_cache(remote).read_text())
    entry = cache[str(copy.resolve())]
    status = copy.stat()
    assert entry == {"size": status.st_size, "mtime_ns": status.st_mtime_ns, "inode": f"{status.st_dev}:{status.st_ino}",
                     "ctime_ns": status.st_ctime_ns, "sha256": real}

    entry["sha256"] = "c" * 64  # the next job takes the cached hash while path, size and mtime match
    hash_cache(remote).write_text(json.dumps(cache))
    assert one()["model"]["sha256"] == "c" * 64

    os.utime(copy, ns=(copy.stat().st_atime_ns, copy.stat().st_mtime_ns + 10**9))  # the model changed
    changed = one()

    assert changed["model"]["sha256"] == real  # hashed again
    assert changed["model"]["verified"] is False
    assert any("changed since its hash was cached" in note for note in changed["notes"])


def test_the_report_and_step_logs_are_copied_back_and_large_files_stay_on_the_machine_listed_with_path_and_size(
        remote, tmp_path):
    program = model_program(tmp_path, """\
        with open("recording.bin", "wb") as handle:  # in the run folder, where the job runs
            handle.write(b"x" * 300000)

        def act(observation):
            return [0.0, 0.0]
    """)
    here = tmp_path / "here"

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=here, machines=registry(tmp_path, scheduler="none"))

    folder = Path(report["runtime_details"]["run_folder"])
    listed = {Path(entry["path"]).relative_to(folder).as_posix(): entry for entry in report["remote_files"]}
    assert listed["recording.bin"] == {"path": str(folder / "recording.bin"), "size": 300000, "machine": "lab-gpu"}
    assert any(name.startswith("model-process/") for name in listed)
    assert not any(name.endswith("trace.jsonl") for name in listed)  # copied back instead
    assert sorted(p.relative_to(here).as_posix() for p in every_file_under(here)) == [
        "report.json", "runs/00-baseline/trace.jsonl", "runs/01-sensor-offset/trace.jsonl"]
    assert json.loads((here / "report.json").read_text())["remote_files"] == report["remote_files"]


@pytest.mark.parametrize("entry", [{}, {"scheduler": "none"}])
def test_a_machine_that_cannot_be_reached_gives_error_outcomes_with_the_reason(remote, tmp_path, monkeypatch, entry):
    monkeypatch.setenv("FAKE_SSH_MODES", json.dumps({"lab-gpu": "refuse"}))

    report = run_request(request(remote_model(tmp_path / "out")), output_dir=tmp_path / "here",
                         machines=registry(tmp_path, **entry))

    for scenario in [report["baseline"]] + report["scenarios"]:
        assert scenario["outcome"] == "error"
        assert "lab-gpu" in scenario["error"] and "reach" in scenario["error"]
    assert (tmp_path / "here" / "report.json").is_file()


def test_a_remote_model_that_never_starts_stops_the_run_with_the_end_of_its_standard_error_as_locally(
        remote, tmp_path):
    program = model_program(tmp_path, """\
        import no_such_package_on_the_cluster

        def act(observation):
            return [0.0, 0.0]
    """)

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program))),
                         machines=registry(tmp_path, scheduler="none"))

    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] == "error"
        assert "did not start" in entry["error"]
        assert "No module named 'no_such_package_on_the_cluster'" in entry["error"]


def test_a_machine_that_is_not_registered_is_refused_before_anything_runs(remote, tmp_path):
    with pytest.raises(ValueError, match="no registered remote machine 'lab-gpu'"):
        run_request(request(remote_model(tmp_path / "out")), machines={})
    assert remote.calls() == []


# --- an environment process on the model's remote machine (user story 33, on the cluster) --------

MOCK_SIM_PROCESS = ROOT / "simulators" / "mock_sim_process.py"


def simulator_program(folder, before=""):
    """The mock_sim copy as an environment process that first notes where it started (its HOME) in
    `<folder>/starts.log`; `before` runs next, before it serves (e.g. to fail to start)."""
    folder.mkdir(exist_ok=True)
    path = folder / "sim.py"
    path.write_text(textwrap.dedent(f"""\
        import os, runpy, sys
        with open({str(folder / "starts.log")!r}, "a") as log:
            log.write(os.environ.get("HOME", "") + "\\n")
        {before}
        runpy.run_path({str(MOCK_SIM_PROCESS)!r}, run_name="__main__")
    """))
    return path


def simulator(program, start_up=20, step=5, scenario=120, **where):
    return dict({"name": "my-sim",
                 "launch_recipe": {"setup": [], "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(program))}"},
                 "time_limits": {"start_up": start_up, "step": step, "scenario": scenario}}, **where)


def starts(folder):
    log = folder / "starts.log"
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize("entry", [{"scheduler": "none"}, {}])
def test_a_simulator_on_the_models_machine_starts_inside_the_job_and_gives_the_same_report_as_locally(
        remote, tmp_path, entry):
    remote.with_slurm()
    local_sim = simulator(simulator_program(tmp_path / "local-sim"))
    local = run_request(request(local_model(), runtime="local", environment_process=local_sim),
                        output_dir=tmp_path / "local")
    program = simulator_program(tmp_path / "remote-sim")

    where = {} if entry else {"machine": "lab-gpu"}  # it runs where the model runs, named or not

    report = run_request(request(remote_model(tmp_path / "out", job_wall_time=600),
                                 environment_process=simulator(program, **where)),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, **entry))

    assert report["environment"] == local["environment"] == "my-sim"
    for key in ("summary", "resilience", "skipped"):
        assert report[key] == _approx(local[key]), key
    assert without_dut([report["baseline"]] + report["scenarios"]) == _approx(
        without_dut([local["baseline"]] + local["scenarios"]))
    for one in [report["baseline"]] + report["scenarios"]:
        assert (tmp_path / "here" / one["step_log"]).read_text() == (tmp_path / "local" / one["step_log"]).read_text()
    homes = starts(tmp_path / "remote-sim")
    assert homes and set(homes) == {str(remote.home)}  # every start, its hello too, inside the job on the machine
    assert len(remote.sbatch_calls()) == (0 if entry else 1)  # one job: no extra one to hear the hello
    assert any(p.parent.name == "environment-process" for p in every_file_under(run_folder(tmp_path / "out")))


def test_the_picker_uses_the_capabilities_the_remote_simulator_declares_in_its_hello_inside_the_job(remote, tmp_path):
    folder = tmp_path / "sim"
    program = simulator_program(folder, before="import json; sys.stdin.readline(); print(json.dumps({'kind': "
                                               "'hello', 'capabilities': ['joint-state'], 'time_step': 0.05, "
                                               "'joint_count': 2}), flush=True); sys.stdin.readline(); sys.exit(0)")
    with pytest.raises(ValueError) as here:
        run_request(request(local_model(), runtime="local", environment_process=simulator(program)))
    (folder / "starts.log").unlink()

    with pytest.raises(ValueError) as there:
        run_request(request(remote_model(tmp_path / "out"), environment_process=simulator(program)),
                    machines=registry(tmp_path, scheduler="none"))

    assert str(there.value) == str(here.value)
    assert "no environment at level 'simulation' provides" in str(there.value) and "joint-command" in str(there.value)
    assert starts(folder) == [str(remote.home)]  # its hello, in the job; nothing on this computer
    left = [p.relative_to(run_folder(tmp_path / "out")).as_posix() for p in every_file_under(run_folder(tmp_path / "out"))]
    assert not any(name.startswith(("runs/", "model-process/")) for name in left)  # no scenario ran, no model started


def test_remote_scenarios_needing_an_undeclared_capability_never_run(remote, tmp_path):
    from test_environment_process import environment_process, environment_program
    from testbed import load_model_types

    plugins = load_model_types()
    plugins["control-policy"].vulnerabilities["sensor-noise"]["required_capabilities"] = ["camera"]
    program = environment_program(tmp_path, capabilities=["joint-state", "joint-command", "instruction"])
    output = tmp_path / "machine"
    settings = request(remote_model(output), scenarios="all", environment_process=environment_process(program))
    heard = []
    report = run_request(settings, model_types=plugins, output_dir=tmp_path / "here",
                         progress=lambda kind, data: heard.append((kind, data)),
                         machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    skipped = {s["vulnerability"]: s["reason"] for s in report["skipped"]["no_environment"]}
    assert "camera" in skipped["sensor-noise"]
    folder = run_folder(output)
    assert not list(folder.glob("runs/*-sensor-noise/trace.jsonl"))
    assert [s["vulnerability"] for s in report["scenarios"]] == [
        "sensor-offset", "worst-of-k", "stuck-joint", "action-delay"]
    stages = [(data["number"], data["of"], data["name"]) for kind, data in heard
              if kind == "stage" and data["stage"] == "scenario"]
    assert stages == [(1, 5, "baseline"), (2, 5, "sensor-offset"), (3, 5, "worst-of-k"),
                      (4, 5, "stuck-joint"), (5, 5, "action-delay")]
    assert json.loads((folder / "report.json").read_text())["scenarios"] == report["scenarios"]
    for entry in report["scenarios"]:
        assert entry["metrics"]["scenario"] == entry["vulnerability"]
        trace = (folder / entry["step_log"]).read_text()
        assert trace and trace == (tmp_path / "here" / entry["step_log"]).read_text()


@pytest.mark.parametrize("entry", [{"scheduler": "none"}, {}])
def test_a_remote_simulator_that_fails_to_start_stops_the_run_before_any_scenario_with_the_end_of_its_stderr_as_locally(
        remote, tmp_path, entry):
    remote.with_slurm()
    folder = tmp_path / "sim"
    program = simulator_program(folder, before="sys.stderr.write('loading scene assets\\n'); "
                                               "import no_such_simulator_package")
    local = run_request(request(local_model(), runtime="local", environment_process=simulator(program)))
    (folder / "starts.log").unlink()

    report = run_request(request(remote_model(tmp_path / "out", job_wall_time=600),
                                 environment_process=simulator(program)),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, **entry))

    entries = [report["baseline"]] + report["scenarios"]
    assert [one["error"] for one in entries] == [one["error"] for one in [local["baseline"]] + local["scenarios"]]
    for one in entries:
        assert one["outcome"] == "error"
        assert "the environment process did not start" in one["error"]
        assert "loading scene assets" in one["error"] and "no_such_simulator_package" in one["error"]
        assert (tmp_path / "here" / one["step_log"]).read_text() == ""  # no scenario ran
    assert starts(folder) == [str(remote.home)]  # started once, in the job, and not again
    left = [p.relative_to(run_folder(tmp_path / "out")).as_posix() for p in every_file_under(run_folder(tmp_path / "out"))]
    assert not any(name.startswith("model-process/") for name in left)  # the model never started


@pytest.mark.parametrize("where, message", [
    ("other-gpu", "environment process lives on 'other-gpu', but the model on 'lab-gpu'"),
    ("here", "environment process lives on 'lab-gpu', but the model on this computer"),
])
def test_a_simulator_on_another_machine_than_its_model_is_refused_before_anything_runs(
        remote, tmp_path, where, message):
    folder = tmp_path / "sim"
    if where == "here":
        bad = request(local_model(), runtime="local",
                      environment_process=simulator(simulator_program(folder), machine="lab-gpu"))
    else:
        bad = request(remote_model(tmp_path / "out"),
                      environment_process=simulator(simulator_program(folder), machine=where))

    with pytest.raises(ValueError, match=message):
        run_request(bad, machines=registry(tmp_path, scheduler="none"))
    assert remote.calls() == [] and starts(folder) == []


REAL_MACHINE = os.environ.get("ROBOT_TESTBED_REAL_MACHINE")


@pytest.mark.skipif(not REAL_MACHINE, reason="set ROBOT_TESTBED_REAL_MACHINE to a registered remote machine's name "
                                             "(and ROBOT_TESTBED_REAL_OUTPUT_FOLDER to a folder it may write in)")
def test_a_small_model_on_my_real_remote_machine_gives_the_same_report_as_locally(tmp_path):
    """Optional: against the user's own machine from ~/.config/robot-testbed/remote-machines.json.

    ROBOT_TESTBED_REAL_OUTPUT_FOLDER (required) is where the run writes; ROBOT_TESTBED_REAL_MODEL (default
    /bin/sh, any small file there) is the file hashed as the model's identity; ROBOT_TESTBED_REAL_WALL_TIME
    (default 600 s) is the job wall time if the machine has Slurm. The model itself is a tiny program the
    launch recipe writes into the run folder, run with the machine's Python and the testbed's wrapper.
    """
    machines = load_machines()
    machine = machines[REAL_MACHINE]
    output = os.environ.get("ROBOT_TESTBED_REAL_OUTPUT_FOLDER")
    if not output:
        pytest.skip("set ROBOT_TESTBED_REAL_OUTPUT_FOLDER to an absolute folder on the machine the run may write in")
    tiny = "def act(observation):\n    return [0.05, -0.05]\n"
    model = {
        "path": os.environ.get("ROBOT_TESTBED_REAL_MODEL", "/bin/sh"), "machine": REAL_MACHINE, "output_folder": output,
        "launch_recipe": {"setup": [f"printf %s {shlex.quote(tiny)} > tiny_model.py"],
                          "start": f"{shlex.quote(machine.python)} \"$ROBOT_TESTBED_CODE/testbed/model_wrapper.py\" "
                                   "tiny_model.py"},
        "time_limits": {"start_up": 120, "step": 10, "scenario": 600,
                        "job_wall_time": float(os.environ.get("ROBOT_TESTBED_REAL_WALL_TIME", "600"))},
    }
    program = model_program(tmp_path, tiny)
    here = {"path": str(program), "launch_recipe": {"start": wrapped(program)},
            "time_limits": {"start_up": 120, "step": 10, "scenario": 600}}

    remote_report = run_request(request(model, runtime={"name": "ssh", "machine": REAL_MACHINE}, scenarios=["sensor-offset"]),
                                machines=machines)
    local = run_request(request(here, runtime="local", scenarios=["sensor-offset"]))

    assert remote_report["baseline"]["outcome"] != "error", remote_report["baseline"].get("error")
    assert remote_report["model"]["sha256"] and remote_report["runtime_details"]["run_folder"].startswith(output)
    assert without_dut([remote_report["baseline"]] + remote_report["scenarios"]) == _approx(
        without_dut([local["baseline"]] + local["scenarios"]))

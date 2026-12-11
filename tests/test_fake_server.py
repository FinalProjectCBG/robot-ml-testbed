"""Ticket 48: the fake remote machine in Docker, its key folder, its fake Slurm, and the remote demo.

Fast tests need no Docker: the remote machine entry's own ssh config file (`ssh_config`, given to
ssh as `-F`), the key folder and the files written there (never in ~/.ssh), the docker commands
the start and stop script gives (a fake `docker` first on PATH), and the fake Slurm commands that go
into the image, run here. The one test that needs the real container is skipped unless Docker
answers and the image is built.
"""
import json
import os
import sys
from pathlib import Path

import pytest

from testbed.machines import load_machines
from test_remote_machines import private_secrets, remote  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent


def test_a_machine_entry_with_its_own_ssh_config_file_gives_ssh_that_file(remote, tmp_path):  # noqa: F811
    config = tmp_path / "fake-server" / "ssh_config"
    machines = load_machines({"machines": [{"name": "fake-server", "host": "robot-testbed-fake-server",
                                            "ssh_config": str(config), "python": sys.executable}]})

    status = machines["fake-server"].check()

    [call] = remote.calls()
    argv = call["argv"]
    assert status == {"status": "connected"}
    assert argv[argv.index("-F") + 1] == str(config) and argv.index("-F") < argv.index("--")
    assert call["host"] == "robot-testbed-fake-server"


def test_a_machine_entry_without_an_ssh_config_file_leaves_ssh_its_own(remote, tmp_path):  # noqa: F811
    machines = load_machines({"machines": [{"name": "lab-gpu", "host": "lab-gpu", "python": sys.executable}]})

    machines["lab-gpu"].check()

    assert "-F" not in remote.calls()[0]["argv"]


@pytest.mark.parametrize("value", ["ssh_config", "", 3, ["/a"]])
def test_an_ssh_config_that_is_not_an_absolute_path_is_refused(value):
    with pytest.raises(ValueError, match="ssh_config. must be an absolute path"):
        load_machines({"machines": [{"name": "m", "host": "m", "ssh_config": value}]})


# --- the fake Slurm commands that go into the image, run here ------------------------------------------------------

import subprocess  # noqa: E402
import time  # noqa: E402

FAKE_SLURM = ROOT / "docker" / "fake-server" / "fake_slurm.py"


class Slurm:
    """The image's fake Slurm, run here with its job state in a folder of the test's own."""

    def __init__(self, state, queue_seconds=0):
        self.state = state
        state.mkdir(exist_ok=True)
        (state / "queue_seconds").write_text(str(queue_seconds))

    def __call__(self, command, *args, env=None):
        done = subprocess.run([sys.executable, str(FAKE_SLURM), command, *args], capture_output=True, text=True,
                              env=dict(os.environ, FAKE_SLURM_STATE=str(self.state), **(env or {})), timeout=30)
        return done

    def submit(self, folder, script, *options, env=None):
        (folder / "job.sh").write_text(script)
        done = self("sbatch", "--parsable", f"--chdir={folder}", f"--output={folder}/job.out",
                    f"--error={folder}/job.err", *options, str(folder / "job.sh"), env=env)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def squeue(self, job):
        return self("squeue", "-h", "-j", job, "-o", "%T|%r|%S").stdout.strip()

    def sacct(self, job):
        return self("sacct", "-j", job, "-n", "-X", "-P", "-o", "State,ExitCode").stdout.strip()

    def wait_for(self, job, until, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if until(self.squeue(job), self.sacct(job)):
                return
            time.sleep(0.05)
        raise AssertionError(f"job {job}: squeue {self.squeue(job)!r}, sacct {self.sacct(job)!r}")


@pytest.fixture
def slurm(tmp_path):
    made = []

    def make(queue_seconds=0):
        made.append(Slurm(tmp_path / "slurm-state", queue_seconds))
        return made[-1]

    yield make
    for each in made:  # nothing the jobs started outlives the test
        for job in each.state.glob("*.json"):
            each("scancel", job.stem)


def test_a_job_waits_in_the_fake_slurm_runs_where_sbatch_says_and_ends_completed(slurm, tmp_path):
    fake = slurm(queue_seconds=1.5)
    folder = tmp_path / "run"
    folder.mkdir()

    job = fake.submit(folder, "#!/bin/sh\necho ran in $(pwd)\n", "--job-name=demo", "--time=00:10:00")
    queued = fake.squeue(job)
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    state, reason, start = queued.split("|")
    assert job.isdigit()
    assert state == "PENDING" and reason == "Priority" and start[:4].isdigit()  # when Slurm expects it to start
    assert fake.squeue(job) == ""  # gone from squeue once it ended; sacct keeps how
    assert fake.sacct(job) == "COMPLETED|0:0"
    assert (folder / "job.out").read_text() == f"ran in {folder.resolve()}\n"


def test_sbatch_without_parsable_says_submitted_batch_job_and_each_job_has_its_own_number(slurm, tmp_path):
    fake = slurm()
    (tmp_path / "a.sh").write_text("#!/bin/sh\ntrue\n")

    first = fake("sbatch", f"--output={tmp_path}/a.out", str(tmp_path / "a.sh")).stdout.strip()
    second = fake("sbatch", "--parsable", f"--output={tmp_path}/b.out", str(tmp_path / "a.sh")).stdout.strip()

    assert first.startswith("Submitted batch job ")
    assert int(second) == int(first.split()[-1]) + 1


def test_the_job_inherits_the_environment_sbatch_was_given(slurm, tmp_path):  # --export=ALL: how secrets reach it
    fake = slurm()
    job = fake.submit(tmp_path, '#!/bin/sh\necho "key=$DEMO_KEY"\n', "--export=ALL", env={"DEMO_KEY": "from-env"})
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("COMPLETED"))

    assert (tmp_path / "job.out").read_text() == "key=from-env\n"
    assert "from-env" not in "".join(p.read_text() for p in fake.state.glob("*.json"))  # never kept in a file


def test_a_failing_job_ends_failed_with_its_exit_code(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\nexit 3\n")
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("FAILED"))

    assert fake.sacct(job) == "FAILED|3:0"


def test_scancel_stops_a_running_job_and_all_it_started(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\necho $$ > pid\nsleep 60 &\necho $! > child\nwait\n")
    fake.wait_for(job, lambda squeue, sacct: squeue.startswith("RUNNING") and (tmp_path / "child").exists())
    child = int((tmp_path / "child").read_text())

    assert fake("scancel", job).returncode == 0
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("CANCELLED"))

    deadline = time.time() + 5
    while time.time() < deadline and _alive(child):
        time.sleep(0.05)
    assert not _alive(child)


def test_a_job_past_its_wall_time_is_stopped_and_ends_timeout(slurm, tmp_path):
    fake = slurm()
    job = fake.submit(tmp_path, "#!/bin/sh\nsleep 60\n", "--time=0:01")  # one second (minutes:seconds)
    fake.wait_for(job, lambda squeue, sacct: sacct.startswith("TIMEOUT"), timeout=15)

    assert fake.sacct(job).startswith("TIMEOUT|")


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


@pytest.fixture
def cluster(tmp_path, monkeypatch):
    """The fake remote machine of the ticket 44 tests (fake ssh), with the image's fake Slurm as its Slurm."""
    from test_remote_runs import Remote

    machine = Remote(tmp_path, monkeypatch)
    for name in ("sbatch", "squeue", "scancel", "sacct"):
        tool = machine.tools / name
        tool.write_text(f'#!/bin/sh\nFAKE_SLURM_STATE="{machine.slurm}" exec "{sys.executable}" "{FAKE_SLURM}" '
                        f'{name} "$@"\n')
        tool.chmod(0o755)
    (machine.slurm / "queue_seconds").write_text("1")
    yield machine
    machine.stop_everything(tmp_path)


def test_the_testbed_runs_a_remote_request_through_the_fake_slurm_of_the_image(cluster, tmp_path):
    from testbed import run_request
    from test_remote_runs import registry, remote_model, request

    events = []
    report = run_request(request(remote_model(tmp_path / "remote-runs", job_wall_time=600)),
                         output_dir=tmp_path / "here", machines=registry(tmp_path),
                         progress=lambda kind, data: events.append(dict(data, kind=kind)))

    queued = [e for e in events if e.get("stage") == "queued"]
    assert report["runtime_details"]["scheduler"] == "slurm"
    assert report["runtime_details"]["job"] == str(1001) and queued and queued[0]["job"] == "1001"
    assert [s["outcome"] for s in report["scenarios"]] and report["baseline"]["outcome"] == "pass"
    assert all(s.get("error") is None for s in [report["baseline"], *report["scenarios"]])
    assert json.loads((cluster.slurm / "1001.json").read_text())["state"] == "COMPLETED"

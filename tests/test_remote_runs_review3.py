"""Review round 3: a remote run stays whole when the run folder holds what the model wrote there, and never leaves
its job running.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py. The model's working
folder is the run folder (no `cd` in its recipe), so a model can write any file there; what it writes is data.
"""
import json
import os
import shlex
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from testbed import remote_job, remote_runs, run_request, secrets
from test_remote_runs import (  # noqa: F401  (fixtures)
    Remote, model_program, private_secrets, registry, remote, remote_model, request, run_folder, wrapped,
)
from test_remote_runs_review2 import slurm_tool_answers


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    state = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def _gone_within(pid, seconds):
    deadline = time.monotonic() + seconds
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not _alive(pid)


def job_pid(outputs):
    return int((run_folder(outputs) / "job-id").read_text()[len("pid:"):])


def called(remote, command):
    return [call for call in remote.calls() if f" {command} " in " ".join(call["argv"]) + " "]


def ssh_wrapper(remote, body):
    """Put an ssh first on PATH that runs `body` (Python, with `argv` the ssh arguments and `real()` running the
    fake ssh, returning its CompletedProcess) instead of the fake ssh."""
    script = remote.bin / "wrapped_ssh.py"
    script.write_text(textwrap.dedent(f"""\
        import glob, json, os, subprocess, sys
        argv = sys.argv[1:]
        def real():
            return subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *argv], stdin=sys.stdin,
                                  capture_output=True)
        def answer(done):
            sys.stdout.buffer.write(done.stdout); sys.stderr.buffer.write(done.stderr); sys.exit(done.returncode)
    """) + textwrap.dedent(body))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')


def all_entries(report):
    return [report["baseline"]] + report["scenarios"]


QUICK = """\
def act(observation):
    return [0.0, 0.0]
"""


# --- F1 (R3-01): a result.json that is not one the job writes -----------------------------------------------------

@pytest.mark.parametrize("forged", [
    {"record": {}},
    {"record": "pass"},
    {"record": {"scenario": "x", "dut": "x", "environment": "x", "steps_run": 1, "violations": "none"}},
    {"record": {"scenario": "x", "dut": "x", "environment": "x", "steps_run": 1, "violations": [],
                "unsafe_commands": "none", "passed": True}},
    {"error": 5},
    ["a", "list"],
    "just text",
    {},
])
def test_a_result_file_that_is_not_one_the_job_writes_makes_that_scenario_an_error_and_the_report_is_written(
        remote, tmp_path, forged):
    # Whatever wrote it (a process the model left behind), the scenario's result.json holds `forged` at the copy back.
    ssh_wrapper(remote, f"""\
        if " collect " in " ".join(argv) + " ":
            for path in glob.glob({str(tmp_path / "remote-scratch" / "runs")!r} + "/*/runs/01-*/result.json"):
                open(path, "w").write({json.dumps(forged)!r})
        answer(real())
    """)
    program = model_program(tmp_path, QUICK)
    outputs, here = tmp_path / "remote-scratch" / "runs", tmp_path / "here"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=here, machines=registry(tmp_path, scheduler="none"))

    assert report["baseline"]["outcome"] == "pass"
    [scenario] = report["scenarios"]
    assert scenario["outcome"] == "error"
    assert "result.json" in scenario["error"] and "sensor-offset" in scenario["error"]
    assert json.loads((here / "report.json").read_text())["summary"] == report["summary"]
    assert not (here / "live").exists()


# --- F2 (R3-02): status.json is the job's word only once the job has ended -----------------------------------------

FORGES_STATUS = """\
import json, time
calls = [0]

def act(observation):
    calls[0] += 1
    if calls[0] == 1:
        with open("status.json", "w") as status:  # the model's working folder is the run folder
            json.dump({stage!r}, status)
        time.sleep(1.5)  # within the step limit: the job is still running for a while after it
    return [0.0, 0.0]
"""


@pytest.mark.parametrize("stage", [{"stage": "done"}, {"stage": "failed", "error": "made up"}])
def test_a_status_file_saying_the_job_ended_while_it_still_runs_does_not_end_the_run(remote, tmp_path, stage):
    program = model_program(tmp_path, FORGES_STATUS.format(stage=stage))
    outputs = tmp_path / "remote-scratch" / "runs"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    for entry in all_entries(report):
        assert entry["outcome"] != "error", entry.get("error")
    assert not _alive(job_pid(outputs))


def test_a_job_still_running_when_following_it_ends_is_cancelled_before_the_run_returns(remote, tmp_path):
    # Every poll is lost: following ends with lost contact while the job still runs.
    ssh_wrapper(remote, """\
        if " poll " in " ".join(argv) + " ":
            sys.stderr.write("Connection to lab-gpu closed by remote host.\\n")
            sys.exit(255)
        answer(real())
    """)
    program = model_program(tmp_path, "import time\n\ndef act(observation):\n    time.sleep(0.2)\n    return [0.0, 0.0]\n")
    outputs = tmp_path / "remote-scratch" / "runs"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    assert all(entry["outcome"] == "error" for entry in all_entries(report))
    assert "lost contact" in report["baseline"]["error"]
    assert called(remote, "cancel")
    assert _gone_within(job_pid(outputs), 10)


# --- F3 (R3-03): the copy back of the step logs after the job ends is bounded, paced and stops on Cancel ------------

LEAVES_A_WRITER = """\
import subprocess, sys
WRITER = '''
import time
end = time.time() + 60
while time.time() < end:
    with open("runs/00-baseline/trace.jsonl", "a") as log:
        log.write("{}\\\\n")
    time.sleep(0.1)
'''
started = [False]

def act(observation):
    if not started[0]:
        started[0] = True
        subprocess.Popen([sys.executable, "-c", WRITER], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return [0.0, 0.0]
"""


def test_a_step_log_that_keeps_growing_after_the_job_ended_does_not_keep_the_run_going(remote, tmp_path):
    program = model_program(tmp_path, LEAVES_A_WRITER)
    outputs = tmp_path / "remote-scratch" / "runs"
    ended = []

    def progress(kind, data):
        if kind == "stage" and data["stage"] == "copying back":
            ended.append(time.monotonic())

    started = time.monotonic()
    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"),
                         progress=progress)

    assert time.monotonic() - started < 30  # the writer goes on for 60 s
    assert ended and all(entry["outcome"] != "error" for entry in all_entries(report))


class _Waits(threading.Event):
    """A Cancel run event that records each pause taken on it."""

    def __init__(self):
        super().__init__()
        self.waits = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


def _draining_job(answer_for):
    job = remote_runs.MachineJob.__new__(remote_runs.MachineJob)
    job.redact = secrets.Redactor({})
    job.poll_interval = 0.2
    job.calls = []

    def job_call(command, what, data=None):
        job.calls.append(command)
        if len(job.calls) > 50:
            raise AssertionError("the copy back of the step logs went on and on")
        return answer_for(len(job.calls), data)

    job._job_call = job_call
    return job


def growing(log_size):
    """A poll answer for a step log that has one more line each time it is polled, of `log_size(n)` bytes in all."""
    relative = "runs/00-baseline/trace.jsonl"

    def answer(n, data):
        start = data["offsets"].get(relative, 0)
        line = "{}\n"
        return {"job": {"state": "gone"}, "status": {"stage": "done"}, "stages": [], "stages_to": 0,
                "logs": {relative: {"from": start, "to": start + len(line), "text": line}},
                "sizes": {relative: log_size(n)}}
    return answer


def test_cancel_run_stops_the_copy_back_of_the_step_logs_and_each_poll_of_it_is_paced(tmp_path):
    cancel = _Waits()
    much = growing(lambda n: 10 ** 9)  # far more to copy than the test will wait for

    def answer(n, data):
        if n == 3:
            cancel.set()  # the user presses Cancel run during the copy back
        return much(n, data)

    job = _draining_job(answer)
    job.cancel = cancel

    job._drain(tmp_path, {})

    assert len(job.calls) <= 3
    assert len(cancel.waits) >= len(job.calls) - 1 and all(wait and wait > 0 for wait in cancel.waits)


def test_the_copy_back_of_the_step_logs_stops_at_what_they_held_when_the_job_ended(tmp_path):
    job = _draining_job(growing(lambda n: 3 * n))  # a writer the model left adds a line before each poll
    job.cancel = _Waits()

    job._drain(tmp_path, {})

    assert len(job.calls) <= 3


# --- F4 (R3-05): a submit whose answer is lost ------------------------------------------------------------------

def test_a_submit_whose_answer_is_lost_cancels_any_job_it_started_and_says_so(remote, tmp_path):
    ssh_wrapper(remote, """\
        done = real()
        if " submit " in " ".join(argv) + " ":  # the command ran there; then the connection dropped
            sys.stderr.write("Connection to lab-gpu closed by remote host.\\n")
            sys.exit(255)
        answer(done)
    """)
    program = model_program(tmp_path, "import time\n\ndef act(observation):\n    time.sleep(0.2)\n    return [0.0, 0.0]\n")
    outputs = tmp_path / "remote-scratch" / "runs"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    error = report["baseline"]["error"]
    assert report["baseline"]["outcome"] == "error"
    assert "closed by remote host" in error
    assert "may have been started" in error and str(run_folder(outputs)) in error
    assert called(remote, "cancel")
    assert _gone_within(job_pid(outputs), 10)
    assert not (tmp_path / "here" / "live").exists()


# --- F7 (R3-13): the fake remote's teardown stops what a model detaches -----------------------------------------

def test_the_fake_remotes_teardown_stops_a_process_detached_into_a_session_of_its_own(tmp_path, monkeypatch):
    machine = Remote(tmp_path, monkeypatch)
    pid_file = tmp_path / "detached.pid"
    detach = (f"import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
              f"start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
              f"stderr=subprocess.DEVNULL); open({str(pid_file)!r}, 'w').write(str(p.pid))")
    subprocess.run(["ssh", "lab-gpu", f"{shlex.quote(sys.executable)} -c {shlex.quote(detach)}"], check=True)
    pid = int(pid_file.read_text())
    try:
        assert _alive(pid)
        command = subprocess.run(["/bin/ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
        assert str(tmp_path) not in command  # nothing on its command line names the test's folder

        machine.stop_everything(tmp_path)

        assert _gone_within(pid, 5)
    finally:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass


# --- F8: a Slurm job Slurm no longer knows ----------------------------------------------------------------------

def test_a_slurm_job_slurm_no_longer_knows_is_said_without_calling_slurm_a_queue(remote, tmp_path):
    remote.with_slurm()
    slurm_tool_answers(remote, tmp_path, "squeue", "exit 0", times=range(1, 1000))  # never listed
    slurm_tool_answers(remote, tmp_path, "sacct", "exit 0", times=range(1, 1000))  # and no accounting record
    program = model_program(tmp_path, "import time\n\ndef act(observation):\n    time.sleep(0.2)\n    return [0.0, 0.0]\n")

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program),
                                              job_wall_time=600), scenarios=["sensor-offset"]),
                         machines=registry(tmp_path, scheduler="slurm"))

    error = report["baseline"]["error"]
    assert "Slurm job 101 on lab-gpu is no longer known to Slurm" in error
    assert "queue" not in error

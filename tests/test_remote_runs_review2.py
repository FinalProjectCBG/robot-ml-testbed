"""Review round 2: a remote run's copy-back, its robustness to what the run folder holds, and its job.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py. The model's working
folder is the run folder (no `cd` in its recipe), so a model can write any file there; what it writes is data.
"""
import json
import os
import sys
import textwrap
import time
from pathlib import Path

import pytest

from testbed import run_request, secrets
from test_remote_runs import (  # noqa: F401  (fixtures)
    model_program, private_secrets, registry, remote, remote_model, request, run_folder, wrapped,
)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    import subprocess
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


def job_pid(outputs):
    return int((run_folder(outputs) / "job-id").read_text()[len("pid:"):])


# --- R2-03: a bad line in stages.jsonl --------------------------------------------------------------------------

BAD_STAGE = """\
import time
with open("stages.jsonl", "a") as history:  # the model's working folder is the run folder
    history.write({line!r} + "\\n")

def act(observation):
    time.sleep(0.02)
    return [0.0, 0.0]
"""


@pytest.mark.parametrize("line", ["not json", json.dumps({"stage": "scenario"}), json.dumps(["a", "list"]),
                                  json.dumps({"stage": "scenario", "number": 0, "of": 2, "name": "planted"}),
                                  json.dumps({"stage": "scenario", "number": True, "of": 2, "name": "planted"}),
                                  json.dumps({"stage": "scenario", "number": 1, "of": "2", "name": "planted"}),
                                  json.dumps({"stage": "scenario", "number": 1, "of": 2, "name": ["planted"]})])
def test_a_bad_line_in_the_stage_history_neither_ends_the_run_nor_leaves_its_job_running(remote, tmp_path, line):
    program = model_program(tmp_path, BAD_STAGE.format(line=line))
    outputs = tmp_path / "remote-scratch" / "runs"
    heard = []

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"),
                         progress=lambda kind, data: heard.append((kind, data)))

    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] != "error", entry.get("error")
    assert not _alive(job_pid(outputs))
    scenarios = [data["name"] for kind, data in heard if kind == "stage" and data["stage"] == "scenario"]
    assert scenarios == ["baseline", "sensor-offset"]  # the job's own stages, nothing made of the bad line


def test_when_following_a_job_breaks_on_this_computer_the_job_is_cancelled(remote, tmp_path):
    # Quick through the baseline, so its step log is in the live mirror; slow from the second scenario on, so the job
    # still runs when following it breaks there.
    program = model_program(tmp_path, """\
        import glob, time

        def act(observation):
            if len(glob.glob("runs/*/trace.jsonl")) > 1:
                time.sleep(0.2)
            return [0.0, 0.0]
    """)
    outputs = tmp_path / "remote-scratch" / "runs"
    mirrored = []

    def progress(kind, data):
        if kind == "stage" and data["stage"] == "scenario" and data["number"] == 2:
            mirrored.extend((tmp_path / "here" / "live").rglob("trace.jsonl"))
            raise OSError("no space left on this computer's disk")  # e.g. the live mirror cannot be written

    with pytest.raises(OSError, match="no space left"):
        run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program))),
                    output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"), progress=progress)

    pid = job_pid(outputs)
    deadline = time.monotonic() + 10
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    assert not _alive(pid)
    assert any(" cancel " in " ".join(call["argv"]) + " " for call in remote.calls())
    assert mirrored  # the baseline's step log was in the live mirror when following broke
    assert not (tmp_path / "here" / "live").exists()  # and the live mirror is not left behind


# --- R2-01: step logs copied back whole --------------------------------------------------------------------------

def records(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def poll_sizes_ssh(remote, tmp_path):
    """ssh that logs, for each poll, the most bytes of one step log its answer sends. Returns the log."""
    log = tmp_path / "poll-sizes"
    sizes = remote.bin / "sizes_ssh.py"
    sizes.write_text(textwrap.dedent(f"""\
        import json, re, subprocess, sys
        done = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]],
                              stdin=sys.stdin, capture_output=True)
        if re.search(r"[0-9a-f]{{64}} poll ", " ".join(sys.argv)) and done.stdout.strip():
            logs = json.loads(done.stdout.strip().splitlines()[-1])["logs"]
            with open({str(log)!r}, "a") as out:
                out.write(str(max([len(chunk["text"]) for chunk in logs.values()] + [0])) + "\\n")
        sys.stdout.buffer.write(done.stdout)
        sys.stderr.buffer.write(done.stderr)
        sys.exit(done.returncode)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{sizes}" "$@"\n')
    return log


# The model writes `lines` into its scenario's step log at its first step, so the log is far over 1 MiB when the
# job ends a moment later, at the first poll (a VLA's camera frames make logs of a few MB the same way).
BIG_LOG = """\
import glob, json
written = False

def act(observation):
    global written
    if not written:
        written = True
        log = sorted(glob.glob("runs/*/trace.jsonl"))[-1]  # the scenario running now
        with open(log, "a") as handle:
            for size in {sizes!r}:
                handle.write(json.dumps({{"phase": "note", "pad": "x" * size}}) + "\\n")
    return [0.0, 0.0]
"""


def test_a_step_log_over_a_mebibyte_is_copied_back_whole_in_polls_of_at_most_about_a_mebibyte(remote, tmp_path):
    log = poll_sizes_ssh(remote, tmp_path)
    program = model_program(tmp_path, BIG_LOG.format(sizes=[10000] * 300))  # 3 MB of 10 KB lines
    outputs = tmp_path / "remote-scratch" / "runs"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    for entry in [report["baseline"]] + report["scenarios"]:
        there = run_folder(outputs) / entry["step_log"]
        assert there.stat().st_size > 3_000_000
        assert records(tmp_path / "here" / entry["step_log"]) == records(there)
    sizes = [int(size) for size in log.read_text().split()]
    assert 0 < max(sizes) <= 2 ** 20  # each poll sends at most 1 MiB of a step log


def test_a_step_log_line_over_a_mebibyte_does_not_stop_the_copy_of_the_lines_after_it(remote, tmp_path):
    program = model_program(tmp_path, BIG_LOG.format(sizes=[100, 1_500_000, 100]))
    outputs = tmp_path / "remote-scratch" / "runs"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"))

    for entry in [report["baseline"]] + report["scenarios"]:
        assert records(tmp_path / "here" / entry["step_log"]) == records(run_folder(outputs) / entry["step_log"])


# --- R2-07: a line in a step log that is not JSON -----------------------------------------------------------------

def test_a_line_that_is_not_json_in_a_remote_step_log_is_skipped_and_the_report_is_still_written(remote, tmp_path):
    program = model_program(tmp_path, """\
        import glob

        def act(observation):
            with open(sorted(glob.glob("runs/*/trace.jsonl"))[-1], "a") as log:  # the scenario running now
                log.write("model debug output\\n")
            return [0.0, 0.0]
    """)
    outputs, here = tmp_path / "remote-scratch" / "runs", tmp_path / "here"

    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=here, machines=registry(tmp_path, scheduler="none"))

    assert json.loads((here / "report.json").read_text())["summary"] == report["summary"]
    assert (run_folder(outputs) / "report.json").is_file()  # kept on the machine too
    assert not (here / "live").exists()  # the live mirror is dropped as after any run
    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] != "error", entry.get("error")
        there = (run_folder(outputs) / entry["step_log"]).read_text().splitlines()
        assert records(here / entry["step_log"]) == [json.loads(line) for line in there if line != "model debug output"]


# --- R2-08: what the run folder holds is blanked of secrets on this computer, during the run too --------------------

MADE_UP = "sk-test-stage-0123456789abcdef"  # a made-up secret value


def test_stage_events_and_the_live_step_log_mirror_are_blanked_of_secrets_while_the_run_goes(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", MADE_UP)
    program = model_program(tmp_path, """\
        import glob, json, os, sys, time
        KEY = os.environ["FAKE_API_KEY"]
        with open("stages.jsonl", "a") as history:  # the run folder's stage history, as the job writes it
            history.write(json.dumps({"stage": "scenario", "number": 1, "of": 1, "name": "key " + KEY,
                                      "step_log": "runs/00-baseline/trace.jsonl"}) + "\\n")
        written = False

        def act(observation):
            global written
            if not written:  # one step-log line holding the key, written in two parts with a poll between them
                written = True
                line = json.dumps({"phase": "note", "text": "key " + KEY}) + "\\n"
                cut = line.index(KEY) + 8  # inside the key
                with open(sorted(glob.glob("runs/*/trace.jsonl"))[-1], "a") as log:
                    log.write(line[:cut])
                    log.flush()
                    time.sleep(1.5)
                    log.write(line[cut:])
            return [0.0, 0.0]
    """)
    outputs, here = tmp_path / "remote-scratch" / "runs", tmp_path / "here"
    heard, mirrored = [], []

    def progress(kind, data):
        heard.append((kind, data))
        if data.get("stage") == "copying back":  # every step log is mirrored by now, and not yet dropped
            mirrored.extend(path.read_text() for path in (here / "live").rglob("*") if path.is_file())

    run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                        env_vars=["FAKE_API_KEY"], scenarios=["sensor-offset"]),
                output_dir=here, machines=registry(tmp_path, scheduler="none"), progress=progress)

    assert any("[secret FAKE_API_KEY]" in data.get("name", "") for kind, data in heard if kind == "stage")
    assert not [event for event in heard if MADE_UP in json.dumps(event)]
    assert mirrored and any("[secret FAKE_API_KEY]" in text for text in mirrored)
    assert not any(MADE_UP in text for text in mirrored)


# --- following a Slurm job: what squeue and sacct say, now and then ------------------------------------------------

def slurm_tool_answers(remote, tmp_path, tool, answer, times, release_at=None):
    """The fake `tool` (squeue or sacct) answers its calls number `times` with `answer` (shell lines), the others as
    Slurm would. With `release_at`, a job held queued (with_slurm(queue=...)) starts at that call, so the calls before
    it happen while the job waits, however slow each poll is."""
    script = remote.tools / tool
    (remote.tools / f"{tool}.real").write_text(script.read_text())
    (remote.tools / f"{tool}.real").chmod(0o755)
    count = tmp_path / f"{tool}-count"
    release = f'[ $n -ge {release_at} ] && echo 0 > "{remote.slurm / "queue"}"\n' if release_at else ""
    script.write_text(f'#!/bin/sh\nn=$(cat {count} 2>/dev/null || echo 0); n=$((n+1)); echo $n > {count}\n'
                      + release +
                      f'case " {" ".join(map(str, times))} " in *" $n "*) {answer};; esac\n'
                      f'exec "$(dirname "$0")/{tool}.real" "$@"\n')


def slurm_run(remote, tmp_path, **options):
    return run_request(request(remote_model(tmp_path / "out", job_wall_time=600), scenarios=["sensor-offset"]),
                       machines=registry(tmp_path, scheduler="slurm"), **options)


def test_a_slurm_job_missing_from_squeue_once_with_no_accounting_record_is_not_taken_as_ended(remote, tmp_path):
    remote.with_slurm(queue=60)  # held queued until the call after the blip, however slow each poll is
    slurm_tool_answers(remote, tmp_path, "squeue", "exit 0", times=[2], release_at=3)  # an empty answer, once
    slurm_tool_answers(remote, tmp_path, "sacct", "exit 0", times=[1])  # and accounting has nothing yet

    report = slurm_run(remote, tmp_path)

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert remote.jobs()["101"]["state"] == "COMPLETED"
    assert int((tmp_path / "sacct-count").read_text()) >= 1  # it was asked, and said nothing the first time
    assert not (remote.slurm / "scancel.log").exists()


def test_squeue_blips_with_good_answers_between_them_never_add_up_to_a_lost_job(remote, tmp_path):
    remote.with_slurm(queue=60)
    slurm_tool_answers(remote, tmp_path, "squeue", "echo 'squeue: error: Socket timed out' >&2; exit 1",
                       times=[2, 4, 6, 8], release_at=9)

    report = slurm_run(remote, tmp_path)

    for entry in [report["baseline"]] + report["scenarios"]:
        assert entry["outcome"] != "error", entry.get("error")
    assert not (remote.slurm / "scancel.log").exists()  # never given up as lost
    assert int((tmp_path / "squeue-count").read_text()) >= 8  # every blip was heard


def test_a_slurm_job_squeue_leaves_out_while_accounting_still_has_it_pending_is_followed_on(remote, tmp_path):
    remote.with_slurm(queue=60)
    slurm_tool_answers(remote, tmp_path, "squeue", "exit 0", times=range(2, 7), release_at=7)  # left out, again and again

    report = slurm_run(remote, tmp_path)

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert int((tmp_path / "squeue-count").read_text()) >= 6
    assert remote.jobs()["101"]["state"] == "COMPLETED"
    assert not (remote.slurm / "scancel.log").exists()


def test_slurms_null_reason_is_not_shown_as_why_a_job_waits(remote, tmp_path):
    remote.with_slurm(queue=60)
    slurm_tool_answers(remote, tmp_path, "squeue", "echo 'PENDING|(null)|N/A'; exit 0", times=[1, 2], release_at=3)
    heard = []

    slurm_run(remote, tmp_path, progress=lambda kind, data: heard.append((kind, data)))

    queued = [data for kind, data in heard if kind == "stage" and data["stage"] == "queued"]
    assert "wait" not in queued[0]  # Slurm gave no reason
    assert all("(null)" not in json.dumps(data) for data in queued)


# --- what the poll answers is data ------------------------------------------------------------------------------

def replaying_ssh(remote, log, text):
    """ssh to a machine whose poll answer, once, also sends `text` as the start of step log `log` again, when part
    of it was copied already and the real answer has nothing new of it (a replayed or out-of-order piece)."""
    replaying = remote.bin / "replaying_ssh.py"
    replaying.write_text(textwrap.dedent(f"""\
        import json, os, re, subprocess, sys
        order = sys.stdin.buffer.read()
        done = subprocess.run([sys.executable, {str(remote.bin / "fake_ssh.py")!r}, *sys.argv[1:]],
                              input=order, capture_output=True)
        out = done.stdout.decode()
        if re.search(r"[0-9a-f]{{64}} poll ", " ".join(sys.argv)) and out.strip():
            answer = json.loads(out.strip().splitlines()[-1])
            copied = json.loads(order or b"{{}}").get("offsets", {{}}).get({log!r}, 0)
            once = {str(remote.bin / "replayed")!r}
            if copied and {log!r} not in answer["logs"] and not os.path.exists(once):
                answer["logs"][{log!r}] = {{"from": 0, "to": {len(text)}, "text": {text!r}}}
                open({str(remote.bin / "replayed")!r}, "a").write("poll\\n")
            out = json.dumps(answer) + "\\n"
        sys.stdout.write(out)
        sys.stderr.write(done.stderr.decode())
        sys.exit(done.returncode)
    """))
    (remote.bin / "ssh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{replaying}" "$@"\n')


def test_a_piece_of_a_step_log_that_does_not_start_where_the_copy_ends_is_not_added_to_it(remote, tmp_path):
    replaying_ssh(remote, "runs/00-baseline/trace.jsonl", json.dumps({"planted": True}) + "\n")
    outputs, here = tmp_path / "remote-scratch" / "runs", tmp_path / "here"

    report = run_request(request(remote_model(outputs), scenarios=["sensor-offset"]), output_dir=here,
                         machines=registry(tmp_path, scheduler="none"))

    assert (remote.bin / "replayed").exists()
    assert records(here / report["baseline"]["step_log"]) == records(run_folder(outputs) / report["baseline"]["step_log"])


# --- the testbed's code on the machine is used only as it was sent ------------------------------------------------

def cached(remote, relative):
    [path] = (remote.home / ".cache" / "robot-testbed" / "code").glob(f"*/{relative}")
    return path


def test_testbed_code_on_the_machine_with_a_file_swapped_for_a_symlink_is_sent_again_before_it_is_used(
        remote, tmp_path):
    machines = registry(tmp_path, scheduler="none")
    one = lambda: run_request(request(remote_model(tmp_path / "out"), scenarios=["sensor-offset"]), machines=machines)
    one()
    job = cached(remote, "testbed/remote_job.py")
    elsewhere = tmp_path / "elsewhere.py"  # the same content, in a file the model could change later
    elsewhere.write_text(job.read_text())
    job.unlink()
    job.symlink_to(elsewhere)

    report = one()

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert not cached(remote, "testbed/remote_job.py").is_symlink()


def test_testbed_code_changed_on_the_machine_while_the_job_waits_in_slurm_is_not_run(remote, tmp_path):
    remote.with_slurm(queue=60)  # held in Slurm until the code is changed
    marker = tmp_path / "changed-code-ran"

    def progress(kind, data):
        if data.get("stage") == "queued" and not marker.with_suffix(".planted").exists():
            job = cached(remote, "testbed/remote_job.py")  # changed by someone there while the job waits
            job.write_text(job.read_text() + f"\nopen({str(marker)!r}, 'w').write('ran')\n")
            marker.with_suffix(".planted").write_text("")
            remote.release_queue()

    report = slurm_run(remote, tmp_path, progress=progress)

    deadline = time.monotonic() + 30  # the job itself: it starts after its wait in Slurm, then ends
    while remote.jobs()["101"]["state"] in ("PENDING", "RUNNING") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert remote.jobs()["101"]["state"] == "FAILED"
    assert marker.with_suffix(".planted").exists() and not marker.exists()
    assert report["baseline"]["outcome"] == "error"
    assert "changed since it was sent" in (run_folder(tmp_path / "out") / "job.err").read_text()


# --- the default poll interval: every few seconds -----------------------------------------------------------------

def test_without_a_poll_interval_the_run_folder_is_polled_every_few_seconds(remote, tmp_path):
    import threading

    from test_remote_security import timed_ssh

    log = timed_ssh(remote, tmp_path)
    program = model_program(tmp_path, "import time\n\ndef act(observation):\n    time.sleep(0.05)\n    return [0.0, 0.0]\n")
    cancel = threading.Event()
    threading.Timer(30, cancel.set).start()  # a poll interval of minutes would leave the run here for them

    report = run_request(request(remote_model(tmp_path / "out", path=program, setup=[], start=wrapped(program)),
                                 runtime={"name": "ssh", "machine": "lab-gpu"}),
                         machines=registry(tmp_path, scheduler="none"), cancel=cancel)

    cancel.set()
    polls = [json.loads(line) for line in log.read_text().splitlines() if json.loads(line)["poll"]]
    gaps = [later["started"] - earlier["ended"] for earlier, later in zip(polls, polls[1:])]
    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    assert gaps and 3 <= max(gaps) <= 8  # remote_runs.POLL_INTERVAL: 5 s

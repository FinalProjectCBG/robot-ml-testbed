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


@pytest.mark.parametrize("line", ["not json", json.dumps({"stage": "scenario"}), json.dumps(["a", "list"])])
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
    program = model_program(tmp_path, "import time\n\ndef act(observation):\n    time.sleep(0.2)\n    return [0.0, 0.0]\n")
    outputs = tmp_path / "remote-scratch" / "runs"

    def progress(kind, data):
        if kind == "stage" and data["stage"] == "scenario":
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
    assert not (tmp_path / "here" / "live").exists()  # nor its live mirror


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

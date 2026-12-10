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

"""R2-03: one bad line in the run folder's stages.jsonl (here appended by the model, whose working folder is the
run folder) ends the run wrongly and leaves the job running on the machine:
 (a) a non-JSON line: every poll fails on the machine (exit 1), which _follow counts as 'lost contact' -> the run
     ends saying contact was lost (it never was) and the job is never cancelled;
 (b) a JSON line without number/of/name: a KeyError escapes _follow and run_request -> no report at all, and the job
     is never cancelled."""
import json, os, signal, time
import pytest
from testbed import run_request
from test_remote_runs import (private_secrets, registry, remote, remote_model, request, model_program, wrapped,  # noqa
                              on_machine)

SLOW_MODEL = """\
import time
with open("stages.jsonl", "a") as f:   # the model's working folder is the run folder
    f.write({line!r} + "\\n")
def act(observation):
    time.sleep(0.05)
    return [0.0, 0.0]
"""


@pytest.mark.parametrize("line", ["not json", json.dumps({"stage": "scenario"})])
def test_bad_stage_line(remote, tmp_path, line):
    program = model_program(tmp_path, SLOW_MODEL.format(line=line))
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, path=program, setup=[], start=wrapped(program))
    try:
        report = run_request(request(model, scenarios=["sensor-offset", "stuck-joint"]), output_dir=tmp_path / "here",
                             machines=registry(tmp_path, scheduler="none"))
        print("REPORT baseline error:", report["baseline"].get("error"))
        outcome = "report"
    except Exception as error:  # noqa
        print("RUN RAISED:", repr(error)[:300])
        outcome = "raised"
    [folder] = list(outputs.iterdir())
    pid = int((folder / "job-id").read_text()[4:])
    try:
        os.kill(pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    print("job process still alive on the 'machine' after run_request returned:", alive,
          "| cancel ever called:", any("cancel" in " ".join(c["argv"]) for c in remote.calls()))
    if alive:
        os.killpg(pid, signal.SIGKILL)
    assert outcome == "report" and not alive

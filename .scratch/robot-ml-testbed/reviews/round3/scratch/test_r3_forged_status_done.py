"""R3: the model (whose working folder is the run folder) writes status.json {"stage": "done"} while the job is still
running. _follow takes it as the job's own word, drains, collects and returns; MachineJob.run never cancels the job.
run_request returns a report whose scenarios 'never ran', while the job keeps running on the machine (with no
scheduler, nothing stops it from then on)."""
import os, time
from testbed import run_request
from test_remote_runs import (private_secrets, registry, remote, remote_model, request, model_program, wrapped,  # noqa
                              on_machine)

MODEL = """\
import json, time
calls = [0]
def act(observation):
    calls[0] += 1
    if calls[0] == 1:
        with open("status.json", "w") as f:   # the model's working folder is the run folder
            json.dump({"stage": "done"}, f)
        time.sleep(3)  # within the 5 s step limit: a slow first step
    return [0.0, 0.0]
"""


def test_forged_done_status(remote, tmp_path):
    program = model_program(tmp_path, MODEL)
    outputs = tmp_path / "remote-scratch" / "runs"
    model = remote_model(outputs, path=program, setup=[], start=wrapped(program))
    t0 = time.monotonic()
    report = run_request(request(model, scenarios=["sensor-offset"]), output_dir=tmp_path / "here",
                         machines=registry(tmp_path, scheduler="none"),
                         progress=lambda kind, data: print(round(time.monotonic() - t0, 2), kind, data.get("stage"),
                                                           data.get("number")))
    for e in [report["baseline"]] + report["scenarios"]:
        print("outcome:", e.get("vulnerability", "baseline"), e["outcome"], "|", (e.get("error") or "")[:200])
    [folder] = list(outputs.iterdir())
    pid = int((folder / "job-id").read_text()[4:])
    time.sleep(1)
    try:
        os.kill(pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    cancelled = any(" cancel " in " ".join(c["argv"]) + " " for c in remote.calls())
    print("job still running after run_request returned:", alive, "| cancel ever called:", cancelled)
    assert not alive and all(e["outcome"] != "error" for e in [report["baseline"]] + report["scenarios"])

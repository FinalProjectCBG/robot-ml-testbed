"""R2-07: one non-JSON line in a remote step log (here written by the model into runs/00-baseline/trace.jsonl in its
working folder, the run folder) makes MachineJob._trace raise JSONDecodeError after the job ended: run_request raises,
no report.json is written here and none is kept on the machine; every scenario's result is lost."""
from testbed import run_request
from test_remote_runs import private_secrets, registry, remote, remote_model, request, model_program, wrapped  # noqa

MODEL = """\
import os
def act(observation):
    with open("runs/00-baseline/trace.jsonl", "a") as f:
        f.write("model debug output\\n")
    return [0.0, 0.0]
"""


def test_bad_trace_line(remote, tmp_path):
    program = model_program(tmp_path, MODEL)
    model = remote_model(tmp_path / "rr", path=program, setup=[], start=wrapped(program))
    try:
        run_request(request(model, scenarios=["sensor-offset"]), output_dir=tmp_path / "here",
                    machines=registry(tmp_path, scheduler="none"))
        raised = None
    except Exception as error:  # noqa
        raised = repr(error)
    print("run_request raised:", raised, "| report.json here:", (tmp_path / "here" / "report.json").exists())
    assert raised is None

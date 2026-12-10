"""R2-08: stage events polled from the machine (stages.jsonl: name, step_log, Slurm wait reason) go to the page's
run events unblanked. Here the model, which holds its secret in its environment, writes it into stages.jsonl in its
working folder (the run folder); the progress event carries the made-up secret value verbatim, while report.json
blanks it."""
import json, time
from testbed import run_request, secrets
from test_remote_runs import private_secrets, registry, remote, remote_model, request, model_program, wrapped  # noqa

FAKE = "sk-FAKE-stage-0123456789abcdef"
MODEL = """\
import json, os
with open("stages.jsonl", "a") as f:
    f.write(json.dumps({"stage": "scenario", "number": 1, "of": 1, "name": "key " + os.environ["FAKE_API_KEY"],
                        "step_log": "runs/00-baseline/trace.jsonl"}) + "\\n")
def act(observation):
    return [0.0, 0.0]
"""


def test_stage_event_secret(remote, tmp_path):
    secrets.set_secret("FAKE_API_KEY", FAKE)
    program = model_program(tmp_path, MODEL)
    model = remote_model(tmp_path / "rr", path=program, setup=[], start=wrapped(program))
    events = []
    report = run_request(request(model, env_vars=["FAKE_API_KEY"], scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"),
                         progress=lambda kind, data: events.append((kind, data)))
    leaked = [e for e in events if FAKE in json.dumps(e)]
    print("events carrying the secret value:", leaked[:1])
    print("secret in report.json:", FAKE in (tmp_path / "here" / "report.json").read_text())
    assert not leaked

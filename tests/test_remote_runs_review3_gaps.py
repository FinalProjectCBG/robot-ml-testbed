"""Review round 3, test gaps: how a remote run ends (failed, killed, a poll lost during the copy back) and still has
its step logs whole, and what of the run folder (stage history, step logs) is read as data.

Tests at the request seam with the fake remote machine of tests/test_remote_runs.py, and at the job's poll. The
model's working folder is the run folder (no `cd` in its recipe), so a model can write any file there.
"""
import json
import signal

import pytest

from testbed import remote_job, run_request
from test_remote_runs import (  # noqa: F401  (fixtures)
    model_program, private_secrets, registry, remote, remote_model, request, run_folder, wrapped,
)
from test_remote_runs_review2 import records
from test_remote_runs_review3 import all_entries, ssh_wrapper


def run_on_the_machine(tmp_path, program, **options):
    outputs = tmp_path / "remote-scratch" / "runs"
    report = run_request(request(remote_model(outputs, path=program, setup=[], start=wrapped(program)),
                                 scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "here", machines=registry(tmp_path, scheduler="none"), **options)
    return report, outputs


# --- a job that ends badly still has its step logs copied back whole ---------------------------------------------

# At its first step the model writes about 5 MB into the step log (a poll sends at most about 1 MiB of it), then
# ends the job: SIGTERM makes the job stop as on an error (it says it failed), SIGKILL kills it without a word.
ENDS_THE_JOB = """\
import glob, json, os, signal
written = False

def act(observation):
    global written
    if not written:
        written = True
        with open(sorted(glob.glob("runs/*/trace.jsonl"))[-1], "a") as log:  # the scenario running now
            for _ in range(500):
                log.write(json.dumps({{"phase": "note", "pad": "x" * 10000}}) + "\\n")
        with open("job-id") as job:
            os.kill(int(job.read()[len("pid:"):]), {signal})
    return [0.0, 0.0]
"""


@pytest.mark.parametrize("ending, said", [(signal.SIGTERM, "failed"), (signal.SIGKILL, "ended before the run finished")],
                         ids=["fails", "is killed"])
def test_a_job_that_fails_or_is_killed_has_its_step_log_copied_back_whole(remote, tmp_path, ending, said):
    program = model_program(tmp_path, ENDS_THE_JOB.format(signal=int(ending)))

    report, outputs = run_on_the_machine(tmp_path, program)

    baseline = report["baseline"]
    assert baseline["outcome"] == "error" and said in baseline["error"], baseline.get("error")
    there = run_folder(outputs) / baseline["step_log"]
    assert there.stat().st_size > 5_000_000
    assert records(tmp_path / "here" / baseline["step_log"]) == records(there)


def test_a_poll_lost_during_the_copy_back_of_the_step_logs_is_tried_again(remote, tmp_path):
    lost = tmp_path / "copy-back-polls"
    # The first poll after the one that heard the job is done (the first of the copy back) gets no answer.
    ssh_wrapper(remote, f"""\
        done = real()
        if " poll " in " ".join(argv) + " " and done.returncode == 0:
            polled = json.loads(done.stdout.decode().strip().splitlines()[-1])
            if polled["job"]["state"] == "gone" and (polled.get("status") or {{}}).get("stage") == "done":
                count = int(open({str(lost)!r}).read()) + 1 if os.path.exists({str(lost)!r}) else 1
                open({str(lost)!r}, "w").write(str(count))
                if count == 2:
                    sys.stderr.write("ssh: connect to host lab-gpu port 22: Operation timed out\\n")
                    sys.exit(255)
        answer(done)
    """)
    program = model_program(tmp_path, "def act(observation):\n    return [0.0, 0.0]\n")

    report, outputs = run_on_the_machine(tmp_path, program)

    assert int(lost.read_text()) >= 3  # the lost poll, and one after it
    for entry in all_entries(report):
        assert entry["outcome"] != "error", entry.get("error")
        assert records(tmp_path / "here" / entry["step_log"]) == records(run_folder(outputs) / entry["step_log"])


# --- the stage history and the step logs are data -----------------------------------------------------------------

def test_a_stage_line_the_job_is_still_writing_is_read_once_it_is_whole(tmp_path):
    history = tmp_path / "stages.jsonl"
    whole = json.dumps({"stage": "starting"}) + "\n"
    scenario = json.dumps({"stage": "scenario", "number": 1, "of": 2, "name": "baseline",
                           "step_log": "runs/00-baseline/trace.jsonl"}) + "\n"
    history.write_text(whole + scenario[:20])  # the job is half-way through writing its second line

    first = remote_job.poll(tmp_path, {})
    history.write_text(whole + scenario)
    second = remote_job.poll(tmp_path, {}, stages_from=first["stages_to"])

    assert first["stages"] == [{"stage": "starting"}]
    assert second["stages"] == [json.loads(scenario)]


@pytest.mark.parametrize("line", ["[1, 2]", "3", '"a step"'])
def test_a_step_log_line_that_is_json_but_not_a_step_is_left_out_of_the_report(remote, tmp_path, line):
    program = model_program(tmp_path, f"""\
        import glob

        def act(observation):
            with open(sorted(glob.glob("runs/*/trace.jsonl"))[-1], "a") as log:  # the scenario running now
                log.write({line!r} + "\\n")
            return [0.0, 0.0]
    """)

    report, outputs = run_on_the_machine(tmp_path, program)

    for entry in all_entries(report):
        assert entry["outcome"] != "error", entry.get("error")
        there = (run_folder(outputs) / entry["step_log"]).read_text().splitlines()
        assert line in there
        assert records(tmp_path / "here" / entry["step_log"]) == [json.loads(step) for step in there if step != line]


@pytest.mark.parametrize("step_log", ["../../elsewhere/trace.jsonl", "/etc/passwd", "runs/00-baseline/../../x.jsonl",
                                      ["runs/00-baseline/trace.jsonl"]])
def test_a_planted_stage_naming_a_step_log_outside_the_run_folders_step_logs_gives_the_page_no_step_log(
        remote, tmp_path, step_log):
    """Since ticket 55 no stage carries a step log at all (the page draws a run only once it has ended, from the step
    logs copied back): a planted one never reaches the page, nor does the job's own."""
    program = model_program(tmp_path, f"""\
        import json
        with open("stages.jsonl", "a") as history:  # the model's working folder is the run folder
            history.write(json.dumps({{"stage": "scenario", "number": 1, "of": 2, "name": "planted",
                                      "step_log": {step_log!r}}}) + "\\n")

        def act(observation):
            return [0.0, 0.0]
    """)
    heard = []

    run_on_the_machine(tmp_path, program, progress=lambda kind, data: heard.append((kind, data)))

    scenarios = {data["name"]: data for kind, data in heard if kind == "stage" and data["stage"] == "scenario"}
    assert "step_log" not in scenarios["planted"]
    assert "step_log" not in scenarios["baseline"]  # the job's own: not followed either

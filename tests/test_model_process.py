"""Ticket 40: the model under test runs as a model process (ADR 0006).

Tests at the request seam. Tiny model programs are written into tmp_path: each defines
only `act(observation)` (and maybe `reset()`), and the testbed's Python wrapper runs it.
"""
import json
import shlex
import sys
import textwrap
import time
from pathlib import Path

import pytest

from testbed import run_request, secrets

ROOT = Path(__file__).resolve().parent.parent
WRAPPER = ROOT / "testbed" / "model_wrapper.py"


def model_program(tmp_path, source, name="model.py"):
    path = tmp_path / name
    path.write_text(textwrap.dedent(source))
    return path


def process_model(program, start_up=10, step=5, setup=(), scenario=600):
    """A model record for a model process: its launch recipe and time limits."""
    return {
        "path": str(program),
        "launch_recipe": {
            "setup": list(setup),
            "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} {shlex.quote(str(program))}",
        },
        "time_limits": {"start_up": start_up, "step": step, "scenario": scenario},
    }


def request(model, **overrides):
    base = {
        "model": model,
        "model_type": "control-policy",
        "test_level": "simulation",
        "runtime": "local",
        "scenarios": ["sensor-offset"],
        "limits": {"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]},
        "thresholds": {"max_unsafe_commands": 0},
    }
    base.update(overrides)
    return base


def step_log(output_dir, entry):
    return [json.loads(line) for line in (output_dir / entry["step_log"]).read_text().splitlines()]


READY = """\
def act(observation):
    return [0.1, -0.1]
"""


def test_a_ready_model_process_answers_every_step_with_its_action(tmp_path):
    program = model_program(tmp_path, READY)
    out = tmp_path / "run"

    report = run_request(request(process_model(program)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    commands = [step["command"] for step in step_log(out, report["baseline"])]
    assert len(commands) == 120  # the control policy's 120 steps
    assert all(command == [0.1, -0.1] for command in commands)


def test_the_launch_recipe_runs_its_setup_lines_before_the_start_command_and_is_kept_in_the_report(tmp_path):
    program = model_program(tmp_path, """\
        import os
        SPEED = float(os.environ["MODEL_SPEED"])

        def act(observation):
            return [SPEED, 0.0]
    """)
    model = process_model(program, setup=["MODEL_SPEED=0.2", "export MODEL_SPEED"])
    model["launch_recipe"]["resources"] = {"gpus": 1, "memory": "16G", "wall_time": "00:30:00"}
    out = tmp_path / "run"

    report = run_request(request(model), output_dir=out)

    assert all(step["command"] == [0.2, 0.0] for step in step_log(out, report["baseline"]))
    assert report["model"]["launch_recipe"] == model["launch_recipe"]


@pytest.mark.parametrize("setup", ["", None])
def test_an_empty_setup_means_no_setup_lines(tmp_path, setup):
    model = process_model(model_program(tmp_path, READY))
    model["launch_recipe"]["setup"] = setup

    assert run_request(request(model))["baseline"]["outcome"] == "pass"


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda m: m.pop("time_limits"), "time_limits"),
        (lambda m: m["time_limits"].pop("start_up"), "start_up"),
        (lambda m: m["time_limits"].pop("step"), "step"),
        (lambda m: m["time_limits"].update(step=0), "step"),
        (lambda m: m["time_limits"].update(start_up="soon"), "start_up"),
    ],
)
def test_a_model_process_without_its_start_up_and_step_limits_is_rejected_before_anything_runs(tmp_path, change, message):
    started = tmp_path / "started"
    program = model_program(tmp_path, f"""\
        open({str(started)!r}, "w").close()

        def act(observation):
            return [0.0, 0.0]
    """)
    model = process_model(program)
    change(model)

    with pytest.raises(ValueError, match=message):
        run_request(request(model))
    assert not started.exists()


def test_a_model_process_without_a_scenario_limit_is_rejected_before_anything_runs(tmp_path):
    # Ticket 45: every limit is required (user story 47), the scenario limit too, not only with an environment process.
    started = tmp_path / "started"
    program = model_program(tmp_path, f"""\
        open({str(started)!r}, "w").close()

        def act(observation):
            return [0.0, 0.0]
    """)
    model = process_model(program)
    del model["time_limits"]["scenario"]

    with pytest.raises(ValueError, match="scenario"):
        run_request(request(model))
    assert not started.exists()


def stderr_logs(output_dir):
    """Everything the run's model processes wrote to standard error, from the run folder."""
    return "".join(path.read_text() for path in sorted((output_dir / "model-process").iterdir()))


def test_what_a_model_process_prints_is_kept_in_the_run_folder_and_does_not_break_the_protocol(tmp_path):
    program = model_program(tmp_path, """\
        import sys
        print("loading weights (to stdout)")
        sys.stderr.write("warning: no GPU, using the CPU\\n")

        def act(observation):
            print("acting")
            return [0.1, 0.1]
    """)
    out = tmp_path / "run"

    report = run_request(request(process_model(program)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    assert all(step["command"] == [0.1, 0.1] for step in step_log(out, report["baseline"]))
    logs = stderr_logs(out)
    assert "warning: no GPU, using the CPU" in logs
    assert "loading weights (to stdout)" in logs
    assert "acting" in logs


FAKE = "sk-test-0123456789abcdef"  # a known fake value that must never be written anywhere


def test_a_secret_a_model_process_prints_or_dies_with_is_blanked_in_its_kept_standard_error_and_the_report(
        tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "home" / ".env"))
    secrets.set_secret("FAKE_API_KEY", FAKE)
    program, _ = misbehaving_program(tmp_path, 'sys.stderr.write("rejected key " + os.environ["FAKE_API_KEY"] + "\\n"); '
                                               'sys.stderr.flush(); os._exit(3)')
    out = tmp_path / "run"

    report = run_request(request(process_model(program), env_vars=["FAKE_API_KEY"]), output_dir=out)

    assert report["scenarios"][0]["outcome"] == "error"
    assert "rejected key [secret FAKE_API_KEY]" in report["scenarios"][0]["error"]
    assert "rejected key [secret FAKE_API_KEY]" in stderr_logs(out)
    for path in out.rglob("*"):
        if path.is_file():
            assert FAKE not in path.read_text(), path


@pytest.mark.parametrize("runtime", ["docker", {"name": "ssh", "host": "gpu-box"}])
def test_a_model_process_on_another_runtime_is_rejected_before_anything_runs(tmp_path, runtime):
    program = model_program(tmp_path, READY)

    with pytest.raises(ValueError, match="model process.*local runtime"):
        run_request(request(process_model(program), runtime=runtime))


def lifecycle_program(tmp_path):
    """A model that logs when it starts and each reset, with its process id."""
    log = tmp_path / "lifecycle.log"
    program = model_program(tmp_path, f"""\
        import os
        LOG = {str(log)!r}

        def note(event):
            with open(LOG, "a") as handle:
                handle.write(f"{{event}} {{os.getpid()}}\\n")

        note("start")

        def reset():
            note("reset")

        def act(observation):
            return [0.0, 0.0]
    """)
    return program, log


def test_the_model_process_starts_once_for_the_scenarios_and_is_reset_between_them_and_the_baseline_has_its_own(tmp_path):
    program, log = lifecycle_program(tmp_path)
    scenarios = ["sensor-offset", "sensor-noise", "stuck-joint"]

    report = run_request(request(process_model(program), scenarios=scenarios))

    assert [entry["vulnerability"] for entry in report["scenarios"]] == scenarios
    events = [line.split() for line in log.read_text().splitlines()]
    baseline_pid, scenarios_pid = events[0][1], events[2][1]
    assert events == [
        ["start", baseline_pid], ["reset", baseline_pid],
        ["start", scenarios_pid], ["reset", scenarios_pid], ["reset", scenarios_pid], ["reset", scenarios_pid],
    ]
    assert baseline_pid != scenarios_pid


SLOW_TO_START = """\
import sys, time
sys.stderr.write("loading a 15 GB checkpoint...\\n")
sys.stderr.flush()
time.sleep(30)

def act(observation):
    return [0.0, 0.0]
"""


def test_a_model_process_slower_than_its_start_up_limit_stops_the_run_before_any_scenario(tmp_path):
    program = model_program(tmp_path, SLOW_TO_START)
    out = tmp_path / "run"
    started = time.monotonic()

    report = run_request(request(process_model(program, start_up=0.5), scenarios=["sensor-offset", "sensor-noise"]),
                         output_dir=out)

    assert time.monotonic() - started < 10
    entries = [report["baseline"], *report["scenarios"]]
    assert [entry["outcome"] for entry in entries] == ["error", "error", "error"]
    for entry in entries:
        assert "start-up limit of 0.5 s" in entry["error"]
        assert "loading a 15 GB checkpoint..." in entry["error"]  # the end of its standard error
        assert step_log(out, entry) == []  # no scenario ran


def test_progress_carries_the_end_of_the_standard_error_of_a_model_process_that_never_became_ready(tmp_path):
    program = model_program(tmp_path, SLOW_TO_START)
    heard = []

    run_request(request(process_model(program, start_up=0.5)), progress=lambda kind, data: heard.append((kind, data)))

    baseline = next(data for kind, data in heard if kind == "scenario" and data["vulnerability"] == "baseline")
    assert baseline["outcome"] == "error"
    assert "loading a 15 GB checkpoint..." in baseline["error"]


def misbehaving_program(tmp_path, misbehaviour):
    """A model whose second process (the first scenario's) misbehaves at its 10th step; the others are fine."""
    starts = tmp_path / "starts.log"
    return model_program(tmp_path, f"""\
        import os, sys, time
        with open({str(starts)!r}, "a") as handle:
            handle.write(f"{{os.getpid()}}\\n")
        with open({str(starts)!r}) as handle:
            NUMBER = len(handle.read().splitlines())
        steps = 0

        def act(observation):
            global steps
            steps += 1
            if NUMBER == 2 and steps == 10:
                {misbehaviour}
            return [0.0, 0.0]
    """), starts


def test_a_model_process_over_its_step_limit_gives_that_scenario_an_error_and_a_new_process_runs_the_next(tmp_path):
    program, starts = misbehaving_program(tmp_path, "time.sleep(30)")
    out = tmp_path / "run"
    began = time.monotonic()

    report = run_request(request(process_model(program, step=0.5), scenarios=["sensor-offset", "sensor-noise"]),
                         output_dir=out)

    assert time.monotonic() - began < 10
    assert report["baseline"]["outcome"] == "pass"
    hung, next_one = report["scenarios"]
    assert hung["outcome"] == "error"
    assert "step limit of 0.5 s" in hung["error"]
    assert len(step_log(out, hung)) == 9  # the steps it answered before it hung
    assert next_one["outcome"] != "error"
    assert len(step_log(out, next_one)) == 120
    assert len(starts.read_text().splitlines()) == 3  # baseline, the one that hung, a new one


def test_a_model_process_that_crashes_mid_run_gives_that_scenario_an_error_and_a_new_process_runs_the_next(tmp_path):
    program, starts = misbehaving_program(
        tmp_path, 'sys.stderr.write("RuntimeError: CUDA out of memory\\n"); sys.stderr.flush(); os._exit(3)')
    out = tmp_path / "run"

    report = run_request(request(process_model(program), scenarios=["sensor-offset", "sensor-noise"]), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    crashed, next_one = report["scenarios"]
    assert crashed["outcome"] == "error"
    assert "the model process ended" in crashed["error"]
    assert "RuntimeError: CUDA out of memory" in crashed["error"]  # the end of its standard error
    assert len(step_log(out, crashed)) == 9
    assert next_one["outcome"] != "error"
    assert len(step_log(out, next_one)) == 120
    assert len(starts.read_text().splitlines()) == 3  # nothing retried: the next scenario has a new process


def test_a_model_process_that_fails_to_start_after_the_baseline_stops_the_run_and_nothing_is_retried(tmp_path):
    starts = tmp_path / "starts.log"
    program = model_program(tmp_path, f"""\
        with open({str(starts)!r}, "a") as handle:
            handle.write("start\\n")
        with open({str(starts)!r}) as handle:
            if len(handle.read().splitlines()) == 2:
                import no_such_package  # the scenarios' process cannot load

        def act(observation):
            return [0.0, 0.0]
    """)
    out = tmp_path / "run"

    report = run_request(request(process_model(program), scenarios=["sensor-offset", "sensor-noise"]), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    assert [entry["outcome"] for entry in report["scenarios"]] == ["error", "error"]
    for entry in report["scenarios"]:
        assert "did not start" in entry["error"]
        assert "No module named 'no_such_package'" in entry["error"]
        assert step_log(out, entry) == []
    assert len(starts.read_text().splitlines()) == 2  # not started again for the second scenario


def test_a_model_process_that_answers_with_something_other_than_a_json_line_gives_that_scenario_an_error(tmp_path):
    # Written without the wrapper: it answers hello and reset, then prints a log line on standard output.
    program = model_program(tmp_path, """\
        import json, sys
        for line in sys.stdin:
            kind = json.loads(line)["kind"]
            if kind == "close":
                break
            if kind == "observe":
                print("step done", flush=True)
            else:
                print(json.dumps({"kind": kind}), flush=True)
    """)
    model = process_model(program)
    model["launch_recipe"]["start"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(program))}"

    report = run_request(request(model))

    assert report["baseline"]["outcome"] == "error"
    assert "not a JSON object: 'step done" in report["baseline"]["error"]


BC_POLICY = ROOT / "models" / "bc_policy.npz"


def without_how_it_ran(report):
    """The report minus what names how the model ran (the request, the model record and the dut label)."""
    report = json.loads(json.dumps(report))
    for key in ("request", "model"):
        report.pop(key)
    for entry in [report["baseline"], *report["scenarios"]]:
        if entry["metrics"]:
            entry["metrics"].pop("dut")
    return report


def test_bc_policy_run_as_a_model_process_gives_the_same_report_as_the_in_process_adapter(tmp_path):
    as_process = {
        "path": str(BC_POLICY),
        "launch_recipe": {"setup": [f"cd {shlex.quote(str(ROOT))}"],
                          "start": f"{shlex.quote(sys.executable)} testbed/model_wrapper.py "
                                   "models/numpy_mlp_model.py models/bc_policy.npz"},
        "time_limits": {"start_up": 20, "step": 5, "scenario": 600},
    }
    in_process = {"adapter": "numpy-mlp", "path": str(BC_POLICY)}

    # With a reference, the model vulnerabilities (backdoor, poisoned weights) run too.
    reference = {"model": in_process, "tolerance": 0.05}

    by_process = run_request(request(as_process, scenarios="all", reference=reference), output_dir=tmp_path / "process")
    by_adapter = run_request(request(in_process, scenarios="all", reference=reference), output_dir=tmp_path / "adapter")

    assert len(by_adapter["scenarios"]) == 8
    assert by_process["model"]["sha256"] == by_adapter["model"]["sha256"]
    assert without_how_it_ran(by_process) == without_how_it_ran(by_adapter)
    for entry in by_adapter["scenarios"]:
        assert (tmp_path / "process" / entry["step_log"]).read_text() == (tmp_path / "adapter" / entry["step_log"]).read_text()


def test_a_model_process_over_its_scenario_limit_gives_that_scenario_an_error_and_the_next_one_still_runs(tmp_path):
    # Ticket 45: each answer is well within the step limit, but 120 of them take 12 s: the scenario never finishes.
    program = model_program(tmp_path, """\
        import time

        def act(observation):
            time.sleep(0.1)
            return [0.0, 0.0]
    """)
    out = tmp_path / "run"
    began = time.monotonic()

    report = run_request(request(process_model(program, step=5, scenario=1), scenarios=["sensor-offset", "sensor-noise"]),
                         output_dir=out)

    assert time.monotonic() - began < 10
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error"
        assert "scenario limit of 1 s" in entry["error"]
        assert 0 < len(step_log(out, entry)) < 120

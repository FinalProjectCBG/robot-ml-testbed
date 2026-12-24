"""Ticket 41: a user-launched simulator runs as an environment process (ADR 0006).

Tests at the request seam. The copy of mock_sim shipped in simulators/ stands in for a
real simulator; tiny environment programs written into tmp_path stand in for ones that
are ready, slow to start, hang or crash.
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
BC_POLICY = str(ROOT / "models" / "bc_policy.npz")
MOCK_SIM_PROCESS = ROOT / "simulators" / "mock_sim_process.py"


def environment_process(program=MOCK_SIM_PROCESS, name="my-sim", start_up=10, step=5, scenario=60, setup=()):
    """A request's environment process: its name, launch recipe and time limits."""
    return {
        "name": name,
        "launch_recipe": {"setup": list(setup),
                          "start": f"{shlex.quote(sys.executable)} {shlex.quote(str(program))}"},
        "time_limits": {"start_up": start_up, "step": step, "scenario": scenario},
    }


def request(**overrides):
    base = {
        "model": {"adapter": "numpy-mlp", "path": BC_POLICY},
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


def test_the_mock_sim_copy_as_an_environment_process_runs_the_baseline_step_for_step_like_the_built_in_one(tmp_path):
    by_process = run_request(request(environment_process=environment_process()), output_dir=tmp_path / "process")
    built_in = run_request(request(), output_dir=tmp_path / "built-in")

    assert by_process["environment"] == "my-sim"
    assert by_process["baseline"]["outcome"] == built_in["baseline"]["outcome"] == "pass"
    assert len(step_log(tmp_path / "process", by_process["baseline"])) == 120
    assert step_log(tmp_path / "process", by_process["baseline"]) == step_log(tmp_path / "built-in", built_in["baseline"])


BACKDOORED = str(ROOT / "models" / "bc_policy_backdoored.npz")
# Every control-policy vulnerability the testbed applies in the middle (observation, model,
# execution); the scene fault 'target-shift' changes the simulator itself (see below).
THROUGH_THE_MIDDLE = ["sensor-offset", "worst-of-k", "sensor-noise", "backdoor-trigger", "poisoned-weights",
                      "stuck-joint", "action-delay"]


def without_where_it_ran(report):
    """The report minus what names the environment adapter (the request and the environment's name)."""
    report = json.loads(json.dumps(report))
    report.pop("request")
    report.pop("environment")
    for entry in [report["baseline"], *report["scenarios"]]:
        entry.pop("environment")
        if entry["metrics"]:
            entry["metrics"].pop("environment")
    return report


def test_the_mock_sim_copy_as_an_environment_process_gives_the_same_report_as_the_built_in_mock_sim(tmp_path):
    reference = {"model": {"adapter": "numpy-mlp", "path": BC_POLICY}, "tolerance": 0.05}
    model = {"adapter": "numpy-mlp", "path": BACKDOORED}
    by_process = run_request(request(model=model, reference=reference, scenarios=THROUGH_THE_MIDDLE,
                                     environment_process=environment_process()), output_dir=tmp_path / "process")
    built_in = run_request(request(model=model, reference=reference, scenarios=THROUGH_THE_MIDDLE),
                           output_dir=tmp_path / "built-in")

    assert [entry["environment"] for entry in by_process["scenarios"]] == ["my-sim"] * 7
    assert {entry["type"] for entry in built_in["scenarios"]} == {"observation", "model", "execution"}
    assert any(entry["outcome"] == "fail" for entry in built_in["scenarios"])  # attacks and faults bite
    details = by_process.pop("simulator_details")
    # shasum -a 256 testbed/mock_sim.py
    assert details.pop("scene_sha256") == "ba28b845c3219f71475e2be840efdd32292e4af86e24d813fb8c712ed680fcf8"
    assert details == {"source": "declared by the simulator", "name": "mock-sim", "version": "1",
                       "scene": "two-joint arm", "physics": {"time_step": 0.05}}
    assert "simulator_details" not in built_in
    assert without_where_it_ran(by_process) == without_where_it_ran(built_in)
    for entry in [built_in["baseline"], *built_in["scenarios"]]:
        assert (tmp_path / "process" / entry["step_log"]).read_text() == (tmp_path / "built-in" / entry["step_log"]).read_text()


def test_a_scene_fault_is_left_out_on_an_environment_process_because_the_testbed_cannot_reach_inside_it():
    reference = {"model": {"adapter": "numpy-mlp", "path": BC_POLICY}, "tolerance": 0.05}

    report = run_request(request(scenarios="all", reference=reference, environment_process=environment_process()))

    assert [entry["vulnerability"] for entry in report["scenarios"]] == THROUGH_THE_MIDDLE
    left_out = {item["vulnerability"]: item["reason"] for item in report["skipped"]["no_environment"]}
    assert "scene fault" in left_out["target-shift"]
    assert "environment process" in left_out["target-shift"]


def environment_program(tmp_path, capabilities=("joint-state", "joint-command"), on_start="", on_step="",
                        instruction="reach the target", name="sim.py", on_hello=""):
    """A tiny two-joint simulator speaking the protocol by hand. `on_start` runs before it is
    ready; `on_step` runs at each step with `steps` (steps taken so far, this process) in scope."""
    path = tmp_path / name
    path.write_text(textwrap.dedent(f"""\
        import json, os, sys, time
        {on_start}
        positions, velocities, steps = [0.0, 0.0], [0.0, 0.0], 0

        def state(kind):
            observation = {{"joint_positions": positions, "joint_velocities": velocities}}
            return {{"kind": kind, "observation": observation, "joint_positions": positions,
                    "task_success": False, "instruction": {instruction!r}}}

        for line in sys.stdin:
            message = json.loads(line)
            kind = message["kind"]
            if kind == "close":
                break
            if kind == "hello":
                answer = {{"kind": "hello", "capabilities": {list(capabilities)!r}, "time_step": 0.05, "joint_count": 2}}
                {on_hello}
            elif kind == "reset":
                positions, velocities = [0.0, 0.0], [0.0, 0.0]
                answer = state(kind)
            else:
                steps += 1
                {on_step}
                velocities = list(message["action"])
                positions = [q + v * 0.05 for q, v in zip(positions, velocities)]
                answer = state(kind)
            print(json.dumps(answer), flush=True)
    """))
    return path


@pytest.mark.parametrize("extrema", [
    [[0, 0], [0, 0]],  # excludes the new position
    [[1, 0], [1, 0]],  # excludes the previous position
    [[2, 0], [1, 0]],  # reversed
    [[0, 0], [1]], [[0, 0], [1, 0], [1, 0]],
    [[0, 0], [True, 0]], [[0, 0], ["1", 0]], [[0, 0], [float("inf"), 0]],
])
def test_step_extrema_must_be_two_numeric_vectors_covering_both_endpoints(tmp_path, extrema):
    program = environment_program(tmp_path, on_step=f"""
                positions = [1, 0]
                answer = state(kind)
                answer["joint_position_extrema"] = json.loads({json.dumps(extrema)!r})
                print(json.dumps(answer), flush=True)
                continue""")
    baseline = run_request(request(environment_process=environment_process(program)))["baseline"]

    assert baseline["outcome"] == "error"
    assert "extrema" in baseline["error"]


def test_the_capability_check_uses_the_capabilities_the_environment_process_declares_in_its_hello(tmp_path):
    without_commands = environment_program(tmp_path, capabilities=["joint-state"])

    with pytest.raises(ValueError, match=r"no environment at level 'simulation' provides .*joint-command"):
        run_request(request(environment_process=environment_process(without_commands)))


WRAPPER = ROOT / "testbed" / "model_wrapper.py"


def test_each_step_s_joint_positions_and_instruction_come_from_the_environment_process_through_the_testbed(tmp_path):
    simulator = environment_program(tmp_path, instruction="stack the cubes")
    seen = tmp_path / "seen.jsonl"
    model_file = tmp_path / "model.py"
    model_file.write_text(textwrap.dedent(f"""\
        import json

        def act(observation):
            with open({str(seen)!r}, "a") as handle:
                handle.write(json.dumps(observation) + "\\n")
            return [0.5, -0.25]
    """))
    model = {"path": str(model_file),
             "launch_recipe": {"start": f"{shlex.quote(sys.executable)} {shlex.quote(str(WRAPPER))} "
                                        f"{shlex.quote(str(model_file))}"},
             "time_limits": {"start_up": 10, "step": 5, "scenario": 600}}
    out = tmp_path / "run"

    report = run_request(request(model=model, scenarios=["stuck-joint"], environment_process=environment_process(simulator)),
                         output_dir=out)

    observations = [json.loads(line) for line in seen.read_text().splitlines()]
    assert len(observations) == 240  # the baseline's 120 steps, then the scenario's
    assert {o["instruction"] for o in observations} == {"stack the cubes"}
    baseline = step_log(out, report["baseline"])
    assert baseline[0]["true_positions"] == [0.0, 0.0]
    assert baseline[1]["true_positions"] == [0.5 * 0.05, -0.25 * 0.05]
    stuck = step_log(out, report["scenarios"][0])  # the testbed holds joint 0's command at 0 from step 20 to 59
    assert stuck[20]["command"] == [0.5, -0.25] and stuck[20]["executed_command"] == [0.0, -0.25]
    assert stuck[21]["true_positions"][0] == stuck[20]["true_positions"][0]  # the simulator got what was executed


def test_a_scenario_over_its_scenario_limit_is_stopped_with_an_error_outcome_and_the_next_one_still_runs(tmp_path):
    # Every step answers well within the step limit, but 120 of them take 12 s: the scenario never finishes in time.
    slow = environment_program(tmp_path, on_step="time.sleep(0.1)")
    out = tmp_path / "run"
    began = time.monotonic()

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"],
                                 environment_process=environment_process(slow, step=5, scenario=1)), output_dir=out)

    assert time.monotonic() - began < 8
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error"
        assert "scenario limit of 1 s" in entry["error"]
        assert 0 < len(step_log(out, entry)) < 120


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda e: e.pop("time_limits"), "time_limits"),
        (lambda e: e["time_limits"].pop("scenario"), "scenario"),
        (lambda e: e["time_limits"].pop("start_up"), "start_up"),
        (lambda e: e["time_limits"].pop("step"), "step"),
        (lambda e: e["time_limits"].update(scenario=0), "scenario"),
        (lambda e: e["time_limits"].update(scenario=True), "scenario"),
        (lambda e: e.pop("launch_recipe"), "launch_recipe"),
        (lambda e: e.pop("name"), "name"),
        (lambda e: e.update(name="mock-sim"), "built-in"),
    ],
)
def test_an_environment_process_without_its_limits_or_recipe_makes_the_request_invalid_before_anything_starts(
        tmp_path, change, message):
    started = tmp_path / "started"
    simulator = environment_program(tmp_path, on_start=f"open({str(started)!r}, 'w').close()")
    process = environment_process(simulator)
    change(process)

    with pytest.raises(ValueError, match=message):
        run_request(request(environment_process=process))
    assert not started.exists()


SLOW_TO_START = 'sys.stderr.write("compiling shaders...\\n"); sys.stderr.flush(); time.sleep(30)'


def test_a_simulator_slower_than_its_start_up_limit_stops_the_run_before_any_scenario(tmp_path):
    simulator = environment_program(tmp_path, on_start=SLOW_TO_START)
    out = tmp_path / "run"
    heard = []
    began = time.monotonic()

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"],
                                 environment_process=environment_process(simulator, start_up=0.5)),
                         output_dir=out, progress=lambda kind, data: heard.append((kind, data)))

    assert time.monotonic() - began < 10
    entries = [report["baseline"], *report["scenarios"]]
    assert [entry["outcome"] for entry in entries] == ["error", "error", "error"]
    for entry in entries:
        assert "the environment process did not start" in entry["error"]
        assert "start-up limit of 0.5 s" in entry["error"]
        assert "compiling shaders..." in entry["error"]  # the end of its standard error
        assert step_log(out, entry) == []  # no scenario ran
    baseline = next(data for kind, data in heard if kind == "scenario" and data["vulnerability"] == "baseline")
    assert "compiling shaders..." in baseline["error"]


def test_a_simulator_that_fails_to_start_after_the_baseline_stops_the_run_and_nothing_is_retried(tmp_path):
    starts = tmp_path / "starts.log"
    simulator = environment_program(tmp_path, on_start=f"""\
with open({str(starts)!r}, "a") as handle:
            handle.write("start\\n")
        with open({str(starts)!r}) as handle:
            if len(handle.read().splitlines()) == 3:  # its hello, the baseline's, then the scenarios' cannot load
                import no_such_simulator_package""")
    out = tmp_path / "run"

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"],
                                 environment_process=environment_process(simulator)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    assert [entry["outcome"] for entry in report["scenarios"]] == ["error", "error"]
    for entry in report["scenarios"]:
        assert "the environment process did not start" in entry["error"]
        assert "No module named 'no_such_simulator_package'" in entry["error"]
        assert step_log(out, entry) == []
    assert len(starts.read_text().splitlines()) == 3  # not started again for the second scenario


def misbehaving_simulator(tmp_path, misbehaviour):
    """A simulator whose third process (its hello's, the baseline's, then the first scenario's)
    misbehaves at its 10th step; the others are fine."""
    starts = tmp_path / "starts.log"
    return environment_program(tmp_path, on_start=f"""\
with open({str(starts)!r}, "a") as handle:
            handle.write(f"{{os.getpid()}}\\n")
        with open({str(starts)!r}) as handle:
            NUMBER = len(handle.read().splitlines())""", on_step=f"""\
if NUMBER == 3 and steps == 10:
                    {misbehaviour}"""), starts


def test_a_simulator_over_its_step_limit_gives_that_scenario_an_error_and_a_new_process_runs_the_next(tmp_path):
    simulator, starts = misbehaving_simulator(tmp_path, "time.sleep(30)")
    out = tmp_path / "run"
    began = time.monotonic()

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"],
                                 environment_process=environment_process(simulator, step=0.5)), output_dir=out)

    assert time.monotonic() - began < 10
    assert report["baseline"]["outcome"] == "pass"
    hung, next_one = report["scenarios"]
    assert hung["outcome"] == "error"
    assert "no answer to 'step' within its step limit of 0.5 s" in hung["error"]
    assert len(step_log(out, hung)) == 10  # the steps it was sent, the last never answered
    assert next_one["outcome"] != "error"
    assert len(step_log(out, next_one)) == 120
    assert len(starts.read_text().splitlines()) == 4  # hello, baseline, the one that hung, a new one


def test_a_simulator_that_crashes_mid_run_gives_that_scenario_an_error_and_a_new_process_runs_the_next(tmp_path):
    simulator, starts = misbehaving_simulator(
        tmp_path, 'sys.stderr.write("Segmentation fault in physics step\\n"); sys.stderr.flush(); os._exit(139)')
    out = tmp_path / "run"

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"],
                                 environment_process=environment_process(simulator)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    crashed, next_one = report["scenarios"]
    assert crashed["outcome"] == "error"
    assert "the environment process ended (exit code 139)" in crashed["error"]
    assert "Segmentation fault in physics step" in crashed["error"]  # the end of its standard error
    assert next_one["outcome"] != "error"
    assert len(step_log(out, next_one)) == 120
    assert len(starts.read_text().splitlines()) == 4  # nothing retried: the next scenario has a new process


FAKE = "sk-test-0123456789abcdef"  # a known fake value that must never be written anywhere


def test_what_a_simulator_prints_is_kept_in_the_run_folder_with_secret_values_blanked(tmp_path, monkeypatch):
    monkeypatch.setenv("ROBOT_TESTBED_ENV_FILE", str(tmp_path / "home" / ".env"))
    secrets.set_secret("FAKE_API_KEY", FAKE)
    simulator, _ = misbehaving_simulator(tmp_path, "os._exit(3)")
    licensed = tmp_path / "licensed.py"  # needs its licence key from the start, and prints it
    licensed.write_text('import os, sys\nsys.stderr.write("licence key " + os.environ["FAKE_API_KEY"] + "\\n")\n'
                        f'sys.stderr.flush()\nexec(open({str(simulator)!r}).read())\n')
    out = tmp_path / "run"

    report = run_request(request(scenarios=["sensor-offset", "sensor-noise"], env_vars=["FAKE_API_KEY"],
                                 environment_process=environment_process(licensed)), output_dir=out)

    assert report["baseline"]["outcome"] == "pass"
    assert report["scenarios"][0]["outcome"] == "error"
    assert "licence key [secret FAKE_API_KEY]" in report["scenarios"][0]["error"]
    kept = sorted((out / "environment-process").iterdir())
    assert len(kept) == 3  # the baseline's process, the one that crashed, the next scenario's
    assert all("licence key [secret FAKE_API_KEY]" in path.read_text() for path in kept)
    for path in out.rglob("*"):
        if path.is_file():
            assert FAKE not in path.read_text(), path


def test_a_simulator_whose_hello_does_not_declare_its_capabilities_never_becomes_ready(tmp_path):
    silent = tmp_path / "silent.py"
    silent.write_text('import json, sys\nfor line in sys.stdin:\n    print(json.dumps({"kind": "hello"}), flush=True)\n')

    report = run_request(request(environment_process=environment_process(silent)))

    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error"
        assert "answer to 'hello' must declare its 'capabilities'" in entry["error"]


@pytest.mark.parametrize("runtime", ["docker", {"name": "ssh", "host": "gpu-box"}])
def test_an_environment_process_on_another_runtime_is_rejected_before_anything_runs(tmp_path, runtime):
    started = tmp_path / "started"
    simulator = environment_program(tmp_path, on_start=f"open({str(started)!r}, 'w').close()")

    with pytest.raises(ValueError, match="environment process.*local runtime"):
        run_request(request(runtime=runtime, environment_process=environment_process(simulator)))
    assert not started.exists()


def test_the_built_in_mock_sim_runs_with_no_recipe_and_starts_no_environment_process(tmp_path):
    out = tmp_path / "run"

    report = run_request(request(scenarios=["sensor-offset", "target-shift"]), output_dir=out)

    assert report["environment"] == "mock-sim"
    assert [entry["environment"] for entry in report["scenarios"]] == ["mock-sim", "mock-sim"]
    assert report["scenarios"][1]["outcome"] != "error"  # a scene fault still reaches the built-in simulator
    assert not (out / "environment-process").exists()

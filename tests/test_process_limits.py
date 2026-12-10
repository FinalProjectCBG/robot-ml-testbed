"""Review round 1 (robustness) of model and environment processes (tickets 40 and 41, ADR 0006).

Tests at the request seam with tiny programs, as tests/test_model_process.py and tests/test_environment_process.py.
"""
import os
import shlex
import sys
import time

import pytest

from testbed import run_request
from test_environment_process import environment_process, environment_program
from test_environment_process import request as environment_request
from test_model_process import model_program, process_model, request


def test_each_model_process_is_sent_close_and_ends(tmp_path):
    heard = tmp_path / "heard.log"
    program = model_program(tmp_path, f"""\
        import json, sys
        for line in sys.stdin:
            kind = json.loads(line)["kind"]
            with open({str(heard)!r}, "a") as log:
                log.write(kind + "\\n")
            if kind == "close":
                with open({str(heard)!r}, "a") as log:
                    log.write("ended\\n")
                break
            answer = {{"kind": kind, "action": [0.0, 0.0]}} if kind == "observe" else {{"kind": kind}}
            print(json.dumps(answer), flush=True)
    """, name="raw_model.py")
    model = process_model(program)
    model["launch_recipe"]["start"] = f"{shlex.quote(sys.executable)} {shlex.quote(str(program))}"

    report = run_request(request(model, scenarios=["sensor-offset"]))

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    kinds = heard.read_text().split()
    assert kinds.count("hello") >= 1 and kinds.count("close") == kinds.count("hello") == kinds.count("ended")
    assert kinds[-2:] == ["close", "ended"]


def test_each_environment_process_is_sent_close_and_ends(tmp_path):
    heard = tmp_path / "heard.log"
    tee = (f"class _Heard:\n    def __iter__(self):\n        for line in sys.__stdin__:\n"
           f"            open({str(heard)!r}, 'a').write(json.loads(line)['kind'] + '\\n')\n            yield line\n"
           "sys.stdin = _Heard()\n"
           f"import atexit; atexit.register(lambda: open({str(heard)!r}, 'a').write('ended\\n'))\n")
    simulator = environment_program(tmp_path, on_start=f"exec({tee!r})")

    report = run_request(environment_request(scenarios=["sensor-offset"],
                                             environment_process=environment_process(simulator)))

    assert report["baseline"]["outcome"] != "error", report["baseline"].get("error")
    kinds = heard.read_text().split()
    assert kinds.count("hello") >= 1 and kinds.count("close") == kinds.count("hello") == kinds.count("ended")
    assert kinds[-2:] == ["close", "ended"]


def test_a_model_process_stuck_near_the_end_of_its_scenario_limit_is_stopped_at_that_limit_not_a_step_later(
        tmp_path):
    program = model_program(tmp_path, """\
        import time
        calls = 0

        def act(observation):
            global calls
            calls += 1
            if calls == 5:  # about half a second into the scenario: stuck
                time.sleep(60)
            time.sleep(0.1)
            return [0.0, 0.0]
    """)
    began = time.monotonic()

    report = run_request(request(process_model(program, step=8, scenario=1), scenarios=["sensor-offset"]),
                         output_dir=tmp_path / "run")

    took = time.monotonic() - began
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and "scenario limit of 1 s" in entry["error"]
    assert took < 6  # two scenarios of about 1 s each (and their starts), never the 8 s step limit


def test_a_model_process_stopped_at_a_limit_is_stopped_with_everything_it_started(tmp_path):
    pids = tmp_path / "children.log"
    program = model_program(tmp_path, f"""\
        import subprocess, time
        child = subprocess.Popen(["sleep", "300"])  # a helper the model starts, as a server or a loader might
        with open({str(pids)!r}, "a") as log:
            log.write(str(child.pid) + "\\n")

        def act(observation):
            time.sleep(60)  # stuck
    """)

    run_request(request(process_model(program, step=1), scenarios=["sensor-offset"]))

    time.sleep(0.5)
    children = [int(pid) for pid in pids.read_text().split()]
    assert children
    for pid in children:
        assert not alive(pid), f"the model process's child {pid} is still running"


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    import subprocess

    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(state) and not state.startswith("Z")


# --- review round 2 ---------------------------------------------------------------------------------------------------

def test_an_environment_process_stuck_near_the_end_of_its_scenario_limit_is_stopped_at_that_limit_not_a_step_later(
        tmp_path):
    simulator = environment_program(tmp_path, on_step="time.sleep(60 if steps == 5 else 0.1)")  # stuck at step 5
    began = time.monotonic()

    report = run_request(environment_request(scenarios=["sensor-offset"],
                                             environment_process=environment_process(simulator, step=8, scenario=1)))

    took = time.monotonic() - began
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and "scenario limit of 1 s" in entry["error"]
    assert took < 6  # two scenarios of about 1 s each (and their starts), never the 8 s step limit


def test_cancelling_a_local_run_stops_a_model_process_in_the_middle_of_a_long_step_at_once(tmp_path):
    import threading

    stuck = tmp_path / "stuck"
    program = model_program(tmp_path, f"""\
        import os, time

        def act(observation):
            if not os.path.exists({str(stuck)!r}):
                open({str(stuck)!r}, "w").write("stuck")
                time.sleep(20)  # one long step, well inside its step limit
            return [0.0, 0.0]
    """)
    cancel, cancelled_at = threading.Event(), []

    def cancel_once_stuck():
        deadline = time.monotonic() + 30
        while not stuck.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        cancelled_at.append(time.monotonic())
        cancel.set()

    threading.Thread(target=cancel_once_stuck, daemon=True).start()
    report = run_request(request(process_model(program, step=60), scenarios=["sensor-offset"]), cancel=cancel)

    assert stuck.exists() and cancelled_at
    assert time.monotonic() - cancelled_at[0] < 5  # killed, not waited for until its 20 s step ends
    for entry in [report["baseline"], *report["scenarios"]]:
        assert entry["outcome"] == "error" and "cancelled by the user" in entry["error"]


@pytest.mark.parametrize("change, message", [
    (lambda limits: limits.update(stepp=5), "unknown fields: stepp"),  # a typo next to the three right ones
])
def test_a_model_process_with_an_unknown_time_limit_is_refused_before_anything_runs(tmp_path, change, message):
    model = process_model(model_program(tmp_path, "def act(observation):\n    return [0.0, 0.0]\n"))
    change(model["time_limits"])

    with pytest.raises(ValueError, match=message):
        run_request(request(model, scenarios=["sensor-offset"]))


def test_a_model_on_this_computer_with_an_output_folder_is_refused_before_anything_runs(tmp_path):
    model = process_model(model_program(tmp_path, "def act(observation):\n    return [0.0, 0.0]\n"))
    model["output_folder"] = str(tmp_path / "runs")

    with pytest.raises(ValueError, match="'output_folder' is for a model on a remote machine"):
        run_request(request(model, scenarios=["sensor-offset"]))

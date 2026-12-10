"""A copy of the built-in mock_sim run as an environment process: the first example.

Launch recipe start command:

    python simulators/mock_sim_process.py

It runs the same arm as the built-in `mock-sim` adapter (testbed/mock_sim.py) and speaks
the environment process protocol (testbed/environment_process.py) on standard input and
output, so a request run on it gives the same report as one run on the built-in adapter.
It uses only Python's standard library, not the testbed's packages.
"""
import importlib.util
import json
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "mock_sim_copy", Path(__file__).resolve().parent.parent / "testbed" / "mock_sim.py")
_mock_sim = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mock_sim)

CAPABILITIES = ["joint-state", "joint-command", "camera", "instruction"]  # as the built-in mock-sim declares


def state(sim, task):
    observation = sim.observe()
    task = task or {}
    return {"observation": observation, "joint_positions": observation["joint_positions"],
            "task_success": sim.task_success(task.get("goal"), task.get("tolerance", 0.05)),
            "instruction": sim.instruction}


def serve(messages, answers):
    sim, task = None, None
    for line in messages:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message.get("kind")
        if kind == "close":
            return
        if kind == "hello":
            answer = {"capabilities": CAPABILITIES, "time_step": _mock_sim.MockArmSim.time_step, "joint_count": 2}
        elif kind == "reset":
            options = message.get("options") or {}
            _mock_sim.MockArmSim.check_options(options)
            sim = _mock_sim.MockArmSim(trigger_at_step=message.get("trigger_at_step"), **options)
            task = message.get("task")
            answer = state(sim, task)
        elif kind == "step":
            sim.step(message["action"])
            answer = state(sim, task)
        else:
            raise ValueError(f"unknown message kind {kind!r}")
        answers.write(json.dumps({"kind": kind, **answer}) + "\n")
        answers.flush()


if __name__ == "__main__":
    answers = sys.stdout
    sys.stdout = sys.stderr  # what the simulator prints must not mix with the protocol
    serve(sys.stdin, answers)

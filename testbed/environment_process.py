"""A user-launched simulator as an environment process (ADR 0006).

An environment adapter is either built in (testbed/runner.py ENVIRONMENTS, such as
`mock-sim`) or an environment process, which a test request describes as

    "environment_process": {
        "name": "my-sim",                                    # how the report names the adapter
        "launch_recipe": {"setup": [...], "start": "python my_sim.py", "resources": {...}},
        "time_limits": {"start_up": 60, "step": 2, "scenario": 600},   # seconds; no defaults
        "machine": "lab-gpu"}                                # optional: it runs where the model runs

It runs where the model runs: on the user's computer, or in the job on the model's remote
machine (testbed/remote_job.py), which hears its hello there. `machine`, if given, must be
the model's own. The testbed starts it from its launch recipe and always sits between it and the model, so
observation, instruction and execution attacks and faults still apply. One JSON object per
line goes each way over its standard input and output (testbed/processes.py):

    {"kind": "hello"}            -> {"kind": "hello", "capabilities": [...], "time_step": 0.05, "joint_count": 2}
    {"kind": "reset", "options": {...}, "trigger_at_step": 20 or null, "task": {...} or null}
                                 -> a state
    {"kind": "step", "action": [...]}  (one joint-velocity command, rad/s per joint)
                                 -> a state
    {"kind": "close"}

where a state is {"observation": {..., "joint_velocities": [...]}, "joint_positions": [...],
"task_success": true or false, "instruction": "..."}. `hello` declares the capabilities the
picker checks against the model type's needs. `options` are the scenario's environment
options, `trigger_at_step` when a backdoor trigger appears in the scene, `task` the
scenario's task (goal, tolerance) if it states one. What it prints to standard error is kept.
"""
import os
import tempfile
import time
from pathlib import Path

from .processes import JsonLinesProcess, ProcessFailure, StartupFailure, check_recipe, check_time_limits
from .secrets import Redactor

KIND = "environment-process"
RECORD_FIELDS = ("name", "launch_recipe", "time_limits", "machine")  # machine: optional
TIME_LIMITS = ("start_up", "step", "scenario")
LEVEL = "simulation"  # an environment process is a simulator


def check_environment_process(spec):
    """Raise ValueError if a request's environment process is incomplete."""
    if not isinstance(spec, dict):
        raise ValueError("request field 'environment_process' must be an object with "
                         f"{', '.join(RECORD_FIELDS)}")
    unknown = set(spec) - set(RECORD_FIELDS)
    if unknown:
        raise ValueError(f"request field 'environment_process' has unknown fields: {', '.join(sorted(unknown))}")
    if not (isinstance(spec.get("name"), str) and spec["name"].strip()):
        raise ValueError("'environment_process.name' must name the simulator")
    if "launch_recipe" not in spec:
        raise ValueError("'environment_process' needs its 'launch_recipe'")
    check_recipe(spec["launch_recipe"])
    check_time_limits(spec.get("time_limits"), TIME_LIMITS, "an environment process")
    if "machine" in spec and not (isinstance(spec["machine"], str) and spec["machine"]):
        raise ValueError("'environment_process.machine' must name the registered remote machine of its model")


def declared_capabilities(spec, secrets=None):
    """Start the environment process once to hear its `hello`: the capabilities it declares.

    `secrets` ({name: value}) are set in its environment, as they are for the run's processes.
    Raises StartupFailure (secret values blanked) if it does not become ready within its start-up limit."""
    secrets = secrets or {}
    redact = Redactor(secrets)
    with tempfile.TemporaryDirectory() as folder:
        try:
            environment = EnvironmentProcess(spec, Path(folder) / "hello.stderr.log", redact,
                                             env=dict(os.environ, **secrets))
        except StartupFailure as failure:
            raise StartupFailure(redact(str(failure))) from None
        environment.close()
    return environment.capabilities


class EnvironmentProcess(JsonLinesProcess):
    """One running environment process, used like a built-in environment adapter."""

    what = "the environment process"
    action_space = "joint-velocity"

    def __init__(self, spec, stderr_path, redact=None, env=None):
        self.limits = spec["time_limits"]
        super().__init__(spec["launch_recipe"], self.limits["start_up"], stderr_path, redact, env)
        hello = self.hello
        capabilities, time_step, joint_count = hello.get("capabilities"), hello.get("time_step"), hello.get("joint_count")
        if not (isinstance(capabilities, list) and all(isinstance(c, str) for c in capabilities)
                and isinstance(time_step, (int, float)) and not isinstance(time_step, bool) and time_step > 0
                and isinstance(joint_count, int) and not isinstance(joint_count, bool) and joint_count > 0):
            self._kill()
            raise StartupFailure(f"{self.what}'s answer to 'hello' must declare its 'capabilities' (a list of names), "
                                 f"'time_step' (seconds) and 'joint_count': {hello!r}")
        self.capabilities, self.time_step, self.joint_count = capabilities, time_step, joint_count
        self._settings = {}

    def prepare(self, trigger_at_step=None, options=None, task=None):
        """The scenario's settings, sent with the next reset."""
        self._settings = {"options": options or {}, "trigger_at_step": trigger_at_step, "task": task}

    def _state(self, message):
        """Ask for the next state, within the step limit and what is left of the scenario limit."""
        left = self._deadline - time.monotonic()
        if left <= 0:
            raise ProcessFailure(f"the scenario did not finish within its scenario limit of {self.limits['scenario']} s")
        if left < self.limits["step"]:
            answer = self._ask(message, left, "scenario", self.limits["scenario"])
        else:
            answer = self._ask(message, self.limits["step"], "step")
        try:
            observation = dict(answer["observation"])
            observation["joint_positions"] = [float(q) for q in answer["joint_positions"]]
            observation["instruction"] = answer["instruction"]
            self.joint_velocities = [float(v) for v in observation["joint_velocities"]]
            self._task_success = bool(answer["task_success"])
        except (KeyError, TypeError, ValueError) as error:
            self._kill()
            raise ProcessFailure(f"its answer to '{message['kind']}' is not a state (observation with "
                                 f"joint_velocities, joint_positions, task_success, instruction): {error!r}") from None
        self.joint_positions = list(observation["joint_positions"])
        self.instruction = observation["instruction"]
        self._observation = observation

    def reset(self):
        """Start a scenario: its scenario limit counts from here (the start-up limit covered starting)."""
        self._deadline = time.monotonic() + self.limits["scenario"]
        self._state({"kind": "reset", **self._settings})

    def observe(self):
        return {key: list(value) if isinstance(value, list) else value for key, value in self._observation.items()}

    def step(self, action):
        self._state({"kind": "step", "action": [float(value) for value in action]})

    def idle_action(self):
        return [0.0] * self.joint_count

    def task_success(self, goal=None, tolerance=0.05):
        """As the environment process last reported it (it judges the scenario's task, sent with reset)."""
        return self._task_success

    def is_stopped(self, tolerance=1e-9):
        return all(abs(velocity) <= tolerance for velocity in self.joint_velocities)

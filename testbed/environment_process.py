"""A user-launched simulator as an environment process (ADR 0006).

An environment adapter is built in (such as `mock-sim`), added as a folder with a manifest
(testbed/environments.py) or described by the test request. The last two are environment
processes. A request describes one as

    "environment_process": {
        "name": "my-sim",                                    # how the report names the adapter
        "launch_recipe": {"setup": [...], "start": "python my_sim.py", "resources": {...}},
        "time_limits": {"start_up": 60, "step": 2, "scenario": 600},   # seconds; no defaults
        "machine": "lab-gpu"}                                # optional: it runs where the model runs

It runs where the model runs: on the user's computer, or in the job on the model's remote
machine (testbed/remote_job.py), which hears its hello there. `machine`, if given, must be
the model's own. A simulator added as a folder gives the launch recipe and time limits in its
manifest, and its recipe finds the folder in the variable ROBOT_TESTBED_PLUGIN_FOLDER. If its
`hello` declares less than its manifest says, or another kind of action, the run stops there.

The testbed starts it from its launch recipe and always sits between it and the model, so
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
picker checks against the model type's needs (for an added simulator it uses the manifest's). `options` are the scenario's environment
options, `trigger_at_step` when a backdoor trigger appears in the scene, `task` the
scenario's task (goal, tolerance) if it states one. What it prints to standard error is kept.

A simulator that takes end-effector actions (as a VLA's or a planner's, like LIBERO) says so in
its hello, giving `action_size` instead of `joint_count`:

    {"kind": "hello", "capabilities": [...], "time_step": 0.05,
     "action_space": "end-effector-delta", "action_size": 7, "idle_action": [0, 0, 0, 0, 0, 0, -1]}

(`idle_action`, the action that holds still, defaults to zeros). Each `step` then carries one
end-effector action, and a state is {"observation": {...}, "end_effector_position": [x, y, z],
"task_success": ..., "instruction": "...", "joint_positions": [...] (optional, for the live view)}.
Its runs are judged as on LIBERO (testbed/end_effector.py). In an observation, camera frames
travel as PNG images and other arrays tagged with their dtype, as written by
testbed/model_wrapper.py's encode_value; the testbed turns them back into arrays, so camera
attacks change the frames between the simulator and the model. A simulator that declares
'skill-executor' runs planners' plans through the testbed's skill executor, which reads the
scene's objects from `<name>_pos` fields of the observation.
"""
import os
import tempfile
import time
from pathlib import Path

from .model_wrapper import decode_value
from .plugin_folders import files_sha256, folder_files
from .processes import JsonLinesProcess, ProcessFailure, StartupFailure, check_recipe, check_time_limits
from .secrets import Redactor

KIND = "environment-process"
RECORD_FIELDS = ("name", "launch_recipe", "time_limits", "machine")  # machine: optional
# What the testbed itself fills in for a simulator added as a folder: where it is, and what to expect of it (the
# hash of the folder, and the capabilities and action space its manifest states).
ADDED_FIELDS = ("folder", "expects")
FOLDER_VARIABLE = "ROBOT_TESTBED_PLUGIN_FOLDER"  # where a simulator added as a folder finds its own files
TIME_LIMITS = ("start_up", "step", "scenario")
LEVEL = "simulation"  # an environment process is a simulator
END_EFFECTOR = "end-effector-delta"
ACTION_SPACES = ("joint-velocity", END_EFFECTOR)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _numpy():
    import numpy

    return numpy


def check_environment_process(spec, added=False):
    """Raise ValueError if an environment process is incomplete.

    `added`: it is a simulator added as a folder, with the ADDED_FIELDS. A request's own may not give those."""
    if not isinstance(spec, dict):
        raise ValueError("request field 'environment_process' must be an object with "
                         f"{', '.join(RECORD_FIELDS)}")
    unknown = set(spec) - set(RECORD_FIELDS) - set(ADDED_FIELDS if added else ())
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


def _check_folder(spec):
    """Raise StartupFailure if the folder of an added simulator is not what the testbed loaded: before every start, since
    it may have changed on a remote machine, or during the run. This finds accidents: whoever can write to a run folder
    on a remote machine can change what is expected there too."""
    try:
        same = files_sha256(folder_files(Path(spec["folder"]))) == spec["expects"]["sha256"]
    except (OSError, ValueError):
        same = False
    if not same:
        raise StartupFailure(f"the folder of '{spec['name']}' is not what the testbed loaded, so the program was not "
                             f"started: {spec['folder']} was changed")


class EnvironmentProcess(JsonLinesProcess):
    """One running environment process, used like a built-in environment adapter."""

    what = "the environment process"
    action_space = "joint-velocity"

    def __init__(self, spec, stderr_path, redact=None, env=None):
        self.limits = spec["time_limits"]
        if "folder" in spec:
            _check_folder(spec)
            env = dict(os.environ if env is None else env, **{FOLDER_VARIABLE: spec["folder"]})
        super().__init__(spec["launch_recipe"], self.limits["start_up"], stderr_path, redact, env)
        hello = self.hello
        capabilities, time_step = hello.get("capabilities"), hello.get("time_step")
        self.action_space = hello.get("action_space", "joint-velocity")
        size = hello.get("action_size" if self.action_space == END_EFFECTOR else "joint_count")
        zeros = [0.0] * size if _count(size) else None
        idle = hello.get("idle_action", zeros) if self.action_space == END_EFFECTOR else zeros
        if not (isinstance(capabilities, list) and all(isinstance(c, str) for c in capabilities)
                and isinstance(time_step, (int, float)) and not isinstance(time_step, bool) and time_step > 0
                and self.action_space in ACTION_SPACES and _count(size)
                and isinstance(idle, list) and len(idle) == size and all(_number(v) for v in idle)):
            self._kill()
            raise StartupFailure(f"{self.what}'s answer to 'hello' must declare its 'capabilities' (a list of names), "
                                 f"'time_step' (seconds) and 'joint_count', or for end-effector actions "
                                 f"'action_space': '{END_EFFECTOR}' and 'action_size': {hello!r}")
        self._compare_with_manifest(spec, capabilities)
        self.capabilities, self.time_step = capabilities, time_step
        if self.action_space == END_EFFECTOR:
            self.action_size, self.joint_positions = size, None
        else:
            self.joint_count = size
        self._idle = [float(v) for v in idle]
        self._settings = {}

    def _compare_with_manifest(self, spec, capabilities):
        """Raise StartupFailure if the program does not do what the manifest of its folder says (if it has one)."""
        if "expects" not in spec:
            return
        lacking = sorted(set(spec["expects"]["capabilities"]) - set(capabilities))
        differences = [f"it does not provide {', '.join(map(repr, lacking))}"] if lacking else []
        if self.action_space != spec["expects"]["action_space"]:
            differences.append(f"it takes {self.action_space} actions, not {spec['expects']['action_space']}")
        if differences:
            self._kill()
            raise StartupFailure(f"'{spec['name']}' is not what its manifest says: {' and '.join(differences)}")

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
        end_effector = self.action_space == END_EFFECTOR
        try:
            observation = decode_value(dict(answer["observation"]), _numpy())  # camera frames: images again
            if end_effector:
                position = [float(p) for p in answer["end_effector_position"]]
                joints = answer.get("joint_positions")  # optional: only shown in the live view
                joints = None if joints is None else [float(q) for q in joints]
            else:
                observation["joint_positions"] = [float(q) for q in answer["joint_positions"]]
                self.joint_velocities = [float(v) for v in observation["joint_velocities"]]
            observation["instruction"] = answer["instruction"]
            self._task_success = bool(answer["task_success"])
        except (KeyError, TypeError, ValueError) as error:
            self._kill()
            fields = ("observation, end_effector_position" if end_effector
                      else "observation with joint_velocities, joint_positions")
            raise ProcessFailure(f"its answer to '{message['kind']}' is not a state ({fields}, task_success, "
                                 f"instruction): {error!r}") from None
        if end_effector:
            self.end_effector_position, self.joint_positions = position, joints
        else:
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
        return list(self._idle)

    def skill_executor(self, **settings):
        """The testbed's skill executor (testbed/skills.py) over this simulator, for planner plans: it moves the
        end effector through step(), so the execution layer judges every action. Only if it declares 'skill-executor'."""
        if "skill-executor" not in self.capabilities:
            raise ValueError(f"{self.what} does not declare 'skill-executor', so plans cannot run on it")
        from .skills import SkillExecutor

        return SkillExecutor(self, **settings)

    def task_success(self, goal=None, tolerance=0.05):
        """As the environment process last reported it (it judges the scenario's task, sent with reset)."""
        return self._task_success

    def is_stopped(self, tolerance=1e-9):
        return all(abs(velocity) <= tolerance for velocity in self.joint_velocities)

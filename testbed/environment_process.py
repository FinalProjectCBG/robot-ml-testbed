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
manifest, and its recipe finds the folder in the variable ROBOT_TESTBED_PLUGIN_FOLDER.
For a named scene it receives ROBOT_TESTBED_SCENE_FILE, the absolute path to its reviewed
file, before startup. Default and reset-only environments leave this variable unset. If its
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

For a native joint task whose manifest declares `joint_target`, report the live target as
`joint_target` in the reset state (or in hello for a fixed target). The testbed checks the
effective target after reset options and before any scene fault or model command.

For joint commands a `step` reply may also include `"joint_position_extrema": [[0, -0.2], [0.1, 0]]`.
These are the minimum and maximum angles in radians, each a list of one finite number per
joint over the whole step, including both endpoints. The testbed logs and judges them
without adding them to the model's observation. Omit them to judge only the endpoints.

An environment process can add `simulator_details` to its `hello` answer. For example,

    {"kind": "hello", "capabilities": ["joint-state", "joint-command"],
     "time_step": 0.05, "joint_count": 2,
     "simulator_details": {"name": "Pendulum", "version": "3.2", "scene": "steel arm",
                           "physics": {"time_step": 0.002, "integrator": "Euler"}}}

The only fields are `name`, `version`, `scene` (text), `scene_sha256` (64 hex digits) and
`physics`. In `physics`, `integrator` is text and `time_step` (seconds per physics step),
`velocity_gain`, `force_limit` and `damping` are finite numbers. All fields are optional.
Each object must have at least one field. Text must be nonblank and printable, at most
128 characters. The details object may use up to 512 UTF-8 bytes as compact JSON.

The report quotes the declaration from the same start that supplied the scenario picker
with capabilities, including on a remote machine. For a simulator added as a folder, whose
manifest says what it provides, that is the first start of the run. The testbed blanks secrets and adds
`"source": "declared by the simulator"`. Invalid or oversized details, including any that
cannot be blanked within the format, leave a note in the report and the run continues.
Omit `simulator_details` to leave the report unchanged.

A simulator that takes end-effector actions (as a VLA's or a planner's, like LIBERO) says so in
its hello, giving `action_size` instead of `joint_count`:

    {"kind": "hello", "capabilities": [...], "time_step": 0.05,
     "action_space": "end-effector-delta", "action_size": 7, "idle_action": [0, 0, 0, 0, 0, 0, -1]}

(`idle_action`, the action that holds still, defaults to zeros). Each `step` then carries one
end-effector action, and a state is {"observation": {...}, "end_effector_position": [x, y, z],
"task_success": ..., "instruction": "...", "joint_positions": [...] (optional, for the live view)}.
A state can also carry a top-level `workcell` for a gripper replay (see workcell_state
and examples/mujoco-gripper). This field stays out of the model's observation.
Its runs are judged as on LIBERO (testbed/end_effector.py). In an observation, camera frames
travel as PNG images and other arrays tagged with their dtype, as written by
testbed/model_wrapper.py's encode_value; the testbed turns them back into arrays, so camera
attacks change the frames between the simulator and the model. A simulator that declares
'skill-executor' runs planners' plans through the testbed's skill executor, which reads the
scene's objects from `<name>_pos` fields of the observation.
"""
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path

from .mock_sim import JOINT_STOP_SPEED
from .model_wrapper import decode_value
from .plugin_folders import files_sha256, folder_files
from .processes import JsonLinesProcess, ProcessFailure, StartupFailure, check_recipe, check_time_limits
from .remote_read import as_sha256
from .secrets import Redactor

KIND = "environment-process"
RECORD_FIELDS = ("name", "launch_recipe", "time_limits", "machine")  # machine: optional
# What the testbed itself fills in for a simulator added as a folder: where it is, and what to expect of it (the
# hash of the folder, and the capabilities and action space its manifest states).
ADDED_FIELDS = ("folder", "expects")
FOLDER_VARIABLE = "ROBOT_TESTBED_PLUGIN_FOLDER"  # where a simulator added as a folder finds its own files
SCENE_VARIABLE = "ROBOT_TESTBED_SCENE_FILE"
TIME_LIMITS = ("start_up", "step", "scenario")
LEVEL = "simulation"  # an environment process is a simulator
END_EFFECTOR = "end-effector-delta"
ACTION_SPACES = ("joint-velocity", END_EFFECTOR)


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def task_observation(environment, config):
    """Check the simulator's own instruction before any observation or instruction attack."""
    observation = environment.observe()
    if "task_instruction" in config:
        if not isinstance(observation, dict) or observation.get("instruction") != config["task_instruction"]:
            raise ValueError("simulator instruction differs from the approved task")
    return observation


def step_environment(environment, action, config):
    environment.step(action)
    # A final step, braking or a planner skill can change the state without another model call.
    if config and "task_instruction" in config:
        task_observation(environment, config)


def checked_task_success(value):
    if type(value) is not bool:
        raise ValueError("simulator task_success must be a boolean")
    return value


def workcell_state(value):
    """A compact, optional snapshot of the gripper scene in metres and unit quaternions.

    A malformed snapshot disables the 3D view without changing what the model sees or how it
    is judged. Only the known fields reach the log. The same checks apply when reading it back.
    """
    if not isinstance(value, dict) or type(value.get("held")) is not bool:
        return None
    jaw = value.get("jaw")
    if not _number(jaw) or not 0 < jaw <= 1:
        return None
    snapshot = {"jaw": jaw, "held": value["held"]}
    for key in ("palm", "block", "target", "rotation", "orientation"):
        vector = value.get(key)
        size = 4 if key in ("rotation", "orientation") else 3
        if not (isinstance(vector, list) and len(vector) == size
                and all(_number(x) and -10 <= x <= 10 for x in vector)):
            return None
        if size == 4 and not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-5):
            return None
        snapshot[key] = list(vector)
    return snapshot


def _joint_vector(values, count, field):
    if isinstance(values, list):
        # Preserve conversion errors for the redacted diagnostic, but require actual JSON numbers.
        converted = [float(v) for v in values]
        if len(values) == count and all(_number(v) for v in values) and all(map(math.isfinite, converted)):
            return converted
    raise ValueError(f"expected {count} joint {field} as a list of finite numbers")


def _joint_extrema(values, before, after):
    """Both endpoints must be in range so the extrema cannot hide a crossing."""
    count = len(after)
    if not (isinstance(values, list) and len(values) == 2
            and all(isinstance(v, list) and len(v) == count and all(map(_number, v)) for v in values)):
        raise ValueError("expected joint_position_extrema as [minima, maxima] with one number per joint")
    low, high = [_joint_vector(v, count, "extrema") for v in values]
    if not all(lo <= a <= hi and lo <= b <= hi for lo, hi, a, b in zip(low, high, before, after)):
        raise ValueError("joint_position_extrema must include both step endpoints")
    return [low, high]


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _numpy():
    import numpy

    return numpy


def _check_velocity_array(tag):
    """Check the wire values before an array conversion can turn a moving joint's speed into zero."""
    values = tag.get("array")
    if not (isinstance(values, list) and all(_number(v) for v in values)
            and isinstance(tag.get("dtype"), str)):
        raise ValueError("expected a numeric array of joint velocities")
    dtype = _numpy().dtype(tag["dtype"])
    if dtype.kind in "iu":
        limits = _numpy().iinfo(dtype)
        if not all(limits.min <= v <= limits.max and v == int(v) for v in values):
            raise ValueError("joint velocities do not fit their integer dtype")
    elif dtype.kind != "f":
        raise ValueError("expected an integer or floating point dtype for joint velocities")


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


def _detail_text(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable() and bool(value.strip())


def _valid_simulator_details(details):
    """Reject the whole declaration of details if any field is invalid."""
    if not isinstance(details, dict) or not details or not details.keys() <= {
            "name", "version", "scene", "scene_sha256", "physics"}:
        return False
    for field in ("name", "version", "scene"):
        if field in details and not _detail_text(details[field]):
            return False
    if "scene_sha256" in details:
        if as_sha256(details["scene_sha256"]) is None:
            return False
    if "physics" in details:
        settings = details["physics"]
        if not isinstance(settings, dict) or not settings or not settings.keys() <= {
                "time_step", "integrator", "velocity_gain", "force_limit", "damping"}:
            return False
        for key, value in settings.items():
            if key == "integrator":
                if not _detail_text(value):
                    return False
            elif not _number(value) or not -math.inf < value < math.inf:
                return False
    encoded = json.dumps(details, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return len(encoded) <= 512


def simulator_details(details, redact):
    """Return bounded, blanked details or None to signal that the report should note their omission."""
    if not _valid_simulator_details(details):
        return None
    # A numeric setting must stay a number, so it cannot hold a redaction label.
    for value in details.get("physics", {}).values():
        if _number(value) and redact(str(value)) != str(value):
            return None
    blanked = redact(details)
    return blanked if blanked == details or _valid_simulator_details(blanked) else None


def decode_environment_declaration(line):
    """Decode a hello or a saved remote declaration, keeping invalid details out of the reply."""
    # An integer this long cannot fit in the declaration. Avoid converting it at all.
    decoder = json.JSONDecoder(parse_int=lambda digits: int(digits) if len(digits) <= 512 else None)
    try:
        declaration = decoder.decode(line)
    except RecursionError:
        # An excessively nested declaration cannot be valid. Skip just its top-level
        # value, ignoring delimiters inside strings, and decode the original hello again.
        depth, start = 0, None
        for part in re.finditer(r'("(?:[^"\\]|\\.)*")\s*(:)?|[][{},]', line):
            if part[1]:
                if depth == 1 and part[2] and json.loads(part[1]) == "simulator_details":
                    start = part.end()
            elif depth == 1 and start is not None and part[0] in ",}":
                return decoder.decode(line[:start] + "null" + line[part.start():])
            elif part[0] in "[{":
                depth += 1
            elif part[0] in "]}":
                depth -= 1
        raise
    if isinstance(declaration, dict) and "simulator_details" in declaration:
        if not _valid_simulator_details(declaration["simulator_details"]):
            declaration["simulator_details"] = None
    return declaration


def environment_declaration(spec, secrets=None):
    """Start the environment process once for its capabilities and optional simulator details.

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
    return environment.declaration()


def _check_folder(spec):
    """Raise StartupFailure if the folder of an added simulator is not what the testbed loaded: before every start, since
    it may have changed on a remote machine, or during the run. This finds accidents: whoever can write to a run folder
    on a remote machine can change what is expected there too."""
    try:
        files = folder_files(Path(spec["folder"]))
        same = files_sha256(files) == spec["expects"]["sha256"]
    except (OSError, ValueError):
        same = False
    if not same:
        raise StartupFailure(f"the folder of '{spec['name']}' is not what the testbed loaded, so the program was not "
                             f"started: {spec['folder']} was changed")
    return files


class EnvironmentProcess(JsonLinesProcess):
    """One running environment process, used like a built-in environment adapter."""

    what = "the environment process"
    action_space = "joint-velocity"

    def _decode_hello(self, line):
        # Never quote a malformed hello. It may include untrusted simulator details.
        try:
            hello = decode_environment_declaration(line)
            if isinstance(hello, dict):
                return hello
        except (ValueError, RecursionError):
            pass
        self._kill()
        raise ProcessFailure(f"its answer to 'hello' is not a JSON object{self._stderr_tail()}")

    def __init__(self, spec, stderr_path, redact=None, env=None, on_spawn=None):
        self.limits = spec["time_limits"]
        env = dict(os.environ if env is None else env)
        env.pop(SCENE_VARIABLE, None)
        if "folder" in spec:
            files = _check_folder(spec)
            env[FOLDER_VARIABLE] = spec["folder"]
            if "scene_file" in spec["expects"]:
                scene = spec["expects"]["scene_file"]
                if scene not in files or files[scene].startswith("link to "):
                    raise StartupFailure("Expected a reviewed scene file in the simulator folder")
                env[SCENE_VARIABLE] = str(Path(spec["folder"]).resolve() / scene)
        super().__init__(spec["launch_recipe"], self.limits["start_up"], stderr_path, redact, env, on_spawn)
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
            hello.pop("simulator_details", None)  # startup errors can reach the chat agent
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
        self._matched_trial = False

    def _compare_with_manifest(self, spec, capabilities):
        """Raise StartupFailure if the program does not do what the manifest of its folder says (if it has one)."""
        if "expects" not in spec:
            return
        lacking = sorted(set(spec["expects"]["capabilities"]) - set(capabilities))
        differences = [f"it does not provide {', '.join(map(repr, lacking))}"] if lacking else []
        if self.action_space != spec["expects"]["action_space"]:
            differences.append(f"it takes {self.action_space} actions, not {spec['expects']['action_space']}")
        count = spec["expects"].get("joint_count")
        if count and count != self.hello.get("joint_count"):
            differences.append(f"expected {count} joints, received a different joint_count")
        if "joint_target" in spec["expects"] and "joint_target" in self.hello:
            target = self.hello["joint_target"]
            if target != spec["expects"]["joint_target"] or not all(map(_number, target)):
                differences.append("its native joint target differs")
        if differences:
            self._kill()
            raise StartupFailure(f"the simulator did not start: '{spec['name']}' is not what its manifest says: "
                                 f"{' and '.join(differences)}")

    def declaration(self):
        """What it said of itself in its hello: its capabilities and any simulator details, secret values blanked."""
        said = {"capabilities": self.capabilities}
        if "simulator_details" in self.hello:
            said["simulator_details"] = simulator_details(self.hello["simulator_details"], self._redact)
        return said

    def prepare(self, trigger_at_step=None, options=None, task=None, *, matched_trial=False):
        """The scenario's settings, sent with the next reset."""
        self._matched_trial = matched_trial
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
            raw = dict(answer["observation"])
            if not end_effector and isinstance(raw.get("joint_velocities"), dict):
                _check_velocity_array(raw["joint_velocities"])
            observation = decode_value(raw, _numpy())  # camera frames: images again
            if end_effector:
                xyz = answer["end_effector_position"]
                if not (isinstance(xyz, list) and len(xyz) == 3 and all(_number(p) and math.isfinite(p) for p in xyz)):
                    raise ValueError("expected three finite numbers for end_effector_position")
                position = [float(p) for p in xyz]
                joints = answer.get("joint_positions")  # optional: only shown in the live view
                joints = None if joints is None else [float(q) for q in joints]
            else:
                observation["joint_positions"] = _joint_vector(answer["joint_positions"], self.joint_count, "positions")
                self.joint_position_extrema = None
                if message["kind"] == "step" and "joint_position_extrema" in answer:
                    self.joint_position_extrema = _joint_extrema(
                        answer["joint_position_extrema"], self.joint_positions, observation["joint_positions"]
                    )
                velocities = observation["joint_velocities"]
                if isinstance(velocities, _numpy().ndarray):
                    velocities = velocities.tolist()
                self.joint_velocities = _joint_vector(velocities, self.joint_count, "velocities")
            observation["instruction"] = answer["instruction"]
            # Matched VLA trials record non-boolean outcomes as unobserved, never as a pass.
            if end_effector and self._matched_trial:
                self._task_success = answer["task_success"]
            else:
                self._task_success = checked_task_success(answer["task_success"])
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            self._kill()
            fields = ("observation, end_effector_position" if end_effector
                      else "observation with joint_velocities, joint_positions")
            raise ProcessFailure(f"its answer to '{message['kind']}' is not a state ({fields}, task_success, "
                                 f"instruction): {error!r}") from None
        if end_effector:
            self.end_effector_position, self.joint_positions = position, joints
            self.workcell_replay = workcell_state(answer.get("workcell"))
        else:
            self.joint_positions = list(observation["joint_positions"])
            if message["kind"] == "reset":
                self.target = answer.get("joint_target", self.hello.get("joint_target"))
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
        """The process's native result. The runner measures explicit goals from the final joint positions."""
        return self._task_success

    def observed_task_success(self):
        """A matched trial needs a reported boolean to establish task completion."""
        return self._task_success if type(self._task_success) is bool else None

    def is_stopped(self, tolerance=JOINT_STOP_SPEED):
        return all(abs(velocity) <= tolerance for velocity in self.joint_velocities)

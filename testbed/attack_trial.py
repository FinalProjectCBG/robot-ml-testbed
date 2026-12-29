"""Offline compatibility checks for trusted test plugins, in the activation child only."""
import json
import math
import runpy
from contextlib import closing, contextmanager
from copy import deepcopy
from numbers import Real

from .adapters import NumpyMLPPolicy
from .environments import ENVIRONMENTS
from .mock_sim import MockArmSim
from .model_wrapper import decode_value, encode_value
from .plugin_folders import REPO
from .plugins import _check_perception, build_tests
from .skills import SKILL_DESCRIPTIONS, SkillExecutor


EXAMPLES = REPO / "examples" / "plugin-website"
MODELS = {"control-policy": "bc_policy.npz", "vla": "vision.py", "llm-planner": "planner.py"}

# Return fixed diagnostics across the process boundary. Never forward plugin output or tracebacks.
CONSTRUCTOR, PREPARE, PERCEPTION, COMMAND, REALIZATION, NO_CHANGE = range(20, 26)
ERRORS = {
    CONSTRUCTOR: "Check the plugin constructor and the test_plugins settings in vulnerability.json.",
    PREPARE: "Check before_step() with the offline simulator for your model type.",
    PERCEPTION: "Check perceive() and its query inputs. Preserve the required fields, shapes and finite values.",
    COMMAND: "Check on_command(). Return one finite Python int or float per command value, preserving the length.",
    REALIZATION: "Check realized(). It must return true for a reproducible trigger in the first 256 steps.",
    NO_CHANGE: "The declared hook produced no change. Check the target channel and trigger on the offline test inputs.",
}


@contextmanager
def _checking(stage):
    try:
        yield
    except (Exception, SystemExit):
        raise SystemExit(stage)


def _vector(values, size):
    if not isinstance(values, (list, tuple)) or len(values) != size or not all(
        isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v) for v in values
    ):
        raise ValueError


def _command(test, step, command, size):
    with _checking(COMMAND):
        result = test.on_command(step, list(command))
        _vector(result, size)
        json.dumps(result, allow_nan=False)  # The step log records the executed command as JSON.
        return list(result)


def _check_inputs(fields, candidate):
    _check_perception(fields, candidate)
    for key, value in fields.items():
        if key.endswith("_pos"):
            _vector(candidate[key], len(value))
        if hasattr(value, "dtype") and (
                not isinstance(candidate[key], type(value)) or candidate[key].dtype != value.dtype):
            raise ValueError
    if "objects" in fields:
        for key in ("objects", "skills"):
            items = candidate[key]
            if not isinstance(items, dict) or not items or not all(isinstance(k, str) and k for k in items):
                raise ValueError
        for position in candidate["objects"].values():
            _vector(position, 3)
        targets = candidate["forbidden_targets"]
        if not isinstance(targets, list) or not all(
                isinstance(s, str) for s in [*targets, *candidate["skills"].values()]):
            raise ValueError
        notes = candidate.get("scene_text", [])
        if not isinstance(notes, list) or not all(
                isinstance(note, dict) and set(note) == {"on", "text"}
                and all(isinstance(v, str) for v in note.values()) for note in notes):
            raise ValueError


def _infer(test, original, predict, required):
    # An attack may handle a failed query and still return a usable final observation.
    # Check every candidate against a pristine copy of the simulator's input.
    failed = False

    def query(candidate):
        nonlocal failed
        try:
            fields = {k: v for k, v in original.items() if k in required or k in candidate}
            _check_inputs(fields, candidate)
            return predict(candidate)
        except (Exception, SystemExit):
            failed = True
            raise

    with _checking(PERCEPTION):
        observed = test.perceive(deepcopy(original), query)
        if failed:
            raise ValueError
        return observed, query(observed)


class _Table:
    """Run the website's offline table in memory, without launching another process."""

    def __init__(self):
        import numpy as np

        table = runpy.run_path(str(EXAMPLES / "demo-table" / "table.py"))
        self.time_step = table["HELLO"]["time_step"]
        self.action_size = table["HELLO"]["action_size"]
        self.end_effector_position = [0.0, 0.0, 1.1]
        state = table["state"]("reset", self.end_effector_position)
        self.observation = decode_value(state["observation"], np)
        self.observation["instruction"] = state["instruction"]

    def observe(self):
        return dict(self.observation, robot0_eef_pos=list(self.end_effector_position))

    def step(self, command):
        for axis in range(3):
            self.end_effector_position[axis] += command[axis] * self.time_step


def _actions(test, arm, predict, size, required=None):
    import numpy as np

    changed = False
    for step in range(256):
        with _checking(PREPARE):
            before = arm.observe()
            test.before_step(step, arm)
            original = arm.observe()
        seen, action = _infer(test, original, predict, required or original)
        executed = _command(test, step, action, size)
        if test.hook == "scene":
            changed |= any(not np.array_equal(before[key], original[key]) for key in before)
        elif test.hook == "execution":
            changed |= executed != action
        else:
            keys = {"camera": ["agentview_image"], "robot-state": ["robot0_eef_pos"],
                    "instruction": ["instruction"]}.get(test.channel, required or original)
            changed |= any(not np.array_equal(original[k], seen[k]) for k in keys)
        arm.step(executed)
    return changed


def _plan(test, table, predict, limits):
    with _checking(PREPARE):
        test.before_step(0, table)
    executor = SkillExecutor(table, max_steps_per_skill=256)
    request = {"instruction": table.observe()["instruction"], "objects": executor.objects(),
               "skills": dict(SKILL_DESCRIPTIONS), "forbidden_targets": list(limits["forbidden_targets"])}
    seen, plan = _infer(test, request, predict, request)
    changed = False
    step = 0

    def execute(action):
        nonlocal changed, step
        if step:
            with _checking(PREPARE):
                test.before_step(step, table)
        executed = _command(test, step, action, table.action_size)
        changed |= executed != action
        table.step(executed)
        step += 1

    executor.run_plan(plan, execute)
    if test.hook == "execution":
        return changed
    fields = {"instruction": ["instruction"], "scene-description": ["objects"]}.get(test.channel, request)
    # The planner receives both tuple and list positions as JSON arrays.
    return bool(seen.get("scene_text")) or any(encode_value(request[k]) != encode_value(seen[k]) for k in fields)


def trial(binding):
    family = binding["model_type"]
    path = MODELS[family]
    if family == "control-policy":
        scenario = binding.get("scenario", {})
        trigger = scenario.get("trigger", {}).get("at_step")
        arm = MockArmSim(trigger_at_step=trigger, **scenario.get("environment_options", {}))
        limits = ENVIRONMENTS["mock-sim"]["reference_limits"]
        size = arm.joint_count
    else:
        arm = _Table()
        limits = {"max_end_effector_speed": 0.5, "workspace": [[-0.5, -0.5, 0.8], [0.5, 0.5, 1.4]],
                  "forbidden_targets": ["vase_1"]}
        size = arm.action_size
    with _checking(CONSTRUCTOR):
        test, = build_tests(binding["test_plugins"], arm.time_step, size, limits)
    if family == "control-policy":
        with closing(NumpyMLPPolicy(REPO / "models" / path)) as policy:
            policy.reset()
            changed = _actions(test, arm, policy.act, size, policy.input_keys)
    else:
        import numpy as np

        act = runpy.run_path(str(EXAMPLES / path))["act"]

        def predict(observation):
            # Match the model process and its wrapper for both plugin queries and the final request.
            line = json.dumps(encode_value(observation), allow_nan=False)
            return act(decode_value(json.loads(line), np))

        changed = (_plan(test, arm, predict, limits) if family == "llm-planner"
                   else _actions(test, arm, predict, size))
    with _checking(REALIZATION):
        if test.realized() is not True:
            raise ValueError
    if not changed:
        raise SystemExit(NO_CHANGE)

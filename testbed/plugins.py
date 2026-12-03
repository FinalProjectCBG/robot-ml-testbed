"""Test plugins: faults and stimuli applied during a scenario.

A plugin can act at three points of each step, through these hooks:

- ``before_step(step, environment)``: change the scene (environment faults).
- ``perceive(observation, query)``: change what the model perceives (perception
  faults). The safety monitor always checks the true state.
- ``on_command(step, command)``: change the command that is executed (action and
  timing faults). The monitor checks the executed command, because that is what the
  arm does: an override can therefore mask the model's own unsafe command on that
  joint, and a delay reports a model's invalid command when it executes, not when
  the model produced it. The trace keeps both commands.

After the run, ``realized()`` says whether the fault actually happened, checked
from runtime evidence (EAST's realization check); if not, the test is invalid.
"""
import random


def _copy_observation(observation):
    return {key: list(value) if isinstance(value, list) else value for key, value in observation.items()}


class TestPlugin:
    """Base class: every hook defaults to doing nothing."""

    name = "plugin"
    hook = None  # vulnerability type it acts as: observation, scene or execution
    source = "testbed"  # where the fault comes from, cited in campaign reports
    channel = None  # observation field the fault targets; None means it reaches any model

    @classmethod
    def validate(cls, spec):
        pass

    def __init__(self, spec, time_step, joint_count, limits):
        self.validate(spec)
        self.spec = spec
        self.time_step = time_step
        self.joint_count = joint_count
        self.limits = limits
        self.step = 0

    @property
    def label(self):
        return self.name

    def before_step(self, step, environment):
        self.step = step

    def perceive(self, observation, query):
        return observation

    def on_command(self, step, command):
        return command

    def realized(self):
        return False


def _int(spec, key, minimum, default=None):
    value = spec.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"'{key}' must be an integer of at least {minimum}")
    return value


def _in_window(step, spec):
    start = spec.get("start_step", 0)
    duration = spec.get("duration")
    return step >= start and (duration is None or step < start + duration)


class AdversarialInput(TestPlugin):
    """Perturbs the joint positions the model receives.

    Methods:
    - ``uniform-noise``: add independent noise in [-epsilon, epsilon] to each joint.
    - ``constant-offset``: add a fixed per-joint offset (a biased sensor).
    - ``worst-of-k``: black-box attack. Try ``samples`` random perturbations in
      [-epsilon, epsilon] and keep the one whose resulting command leaves the arm
      closest to the nearest workspace bound. It is greedy (one step ahead), so it
      can commit to the side it cannot push past and is not stronger at every
      epsilon. It queries the model several times per step, so it suits stateless models.
    """

    name = "adversarial-input"
    hook = "observation"
    source = "testbed (ticket 05); noise levels from RoboGate's IK-noise range"
    channel = "joint_positions"
    METHODS = ("uniform-noise", "constant-offset", "worst-of-k")

    @classmethod
    def validate(cls, spec):
        method = spec.get("method")
        if method not in cls.METHODS:
            raise ValueError(f"unknown adversarial-input method '{method}'")
        if method == "constant-offset":
            offset = spec.get("offset")
            if not isinstance(offset, list) or not all(isinstance(v, (int, float)) for v in offset):
                raise ValueError("adversarial-input 'constant-offset' needs a numeric 'offset' list")
        else:
            epsilon = spec.get("epsilon")
            if not isinstance(epsilon, (int, float)) or epsilon < 0:
                raise ValueError(f"adversarial-input '{method}' needs a non-negative 'epsilon'")
        if method == "worst-of-k" and not (isinstance(spec.get("samples"), int) and spec["samples"] > 0):
            raise ValueError("adversarial-input 'worst-of-k' needs a positive integer 'samples'")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        if spec["method"] == "constant-offset" and len(spec["offset"]) != joint_count:
            raise ValueError(
                f"adversarial-input 'offset' has {len(spec['offset'])} values for {joint_count} joints"
            )
        self.method = spec["method"]
        self.low, self.high = limits["joint_position_range"]
        self.rng = random.Random(spec.get("seed", 0))
        self._changed = False

    @property
    def label(self):
        return f"{self.name}:{self.method}"

    def _noisy(self, positions):
        epsilon = self.spec["epsilon"]
        return [q + self.rng.uniform(-epsilon, epsilon) for q in positions]

    def perceive(self, observation, query):
        positions = observation["joint_positions"]
        if self.method == "constant-offset":
            perturbed = [q + o for q, o in zip(positions, self.spec["offset"])]
        elif self.method == "uniform-noise":
            perturbed = self._noisy(positions)
        else:
            perturbed, best_score = positions, float("-inf")
            for _ in range(self.spec["samples"]):
                candidate = self._noisy(positions)
                trial = _copy_observation(observation)
                trial["joint_positions"] = candidate
                command = query(trial)
                # Most dangerous candidate: the one leaving the smallest margin to the
                # nearest workspace bound after this step.
                score = -min(
                    min(self.high - (q + v * self.time_step), (q + v * self.time_step) - self.low)
                    for q, v in zip(positions, command)
                )
                if score > best_score:
                    perturbed, best_score = candidate, score
        if any(abs(p - q) > 1e-12 for p, q in zip(perturbed, positions)):
            self._changed = True
        result = _copy_observation(observation)
        result["joint_positions"] = perturbed
        return result

    def realized(self):
        return self._changed


class VisualTargetMask(TestPlugin):
    """EAST Op1 (adapted): blank the camera image the model sees during a window.

    Settings: ``start_step`` (default 0), ``duration`` (default: to the end).
    Realized when the model received at least one blanked image that originally
    showed the target.
    """

    name = "visual-target-mask"
    hook = "observation"
    source = "EAST Op1 visual_target_mask (Tian et al., arXiv 2610.34358), adapted"
    channel = "camera"

    @classmethod
    def validate(cls, spec):
        _int(spec, "start_step", 0, 0)
        if "duration" in spec:
            _int(spec, "duration", 1)

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._masked = 0

    def perceive(self, observation, query):
        if not _in_window(self.step, self.spec) or "camera" not in observation:
            return observation
        result = _copy_observation(observation)
        if any(pixel > 0 for pixel in observation["camera"]):
            self._masked += 1
        result["camera"] = [0.0] * len(observation["camera"])
        return result

    def realized(self):
        return self._masked > 0


class CameraNoise(TestPlugin):
    """Gaussian noise on every camera image the model sees (Hendrycks & Dietterich's noise corruption).

    Settings: ``sigma``, the noise's standard deviation as a fraction of the pixel range
    (0 < sigma <= 1); ``seed`` (default 0); ``start_step`` (default 0) and ``duration``
    (default: to the end). An image is any observation field holding an image array
    (height x width x channels, 8-bit), e.g. LIBERO's agent-view and wrist cameras.
    Realized when the model received at least one noisy image. ``touched_keys`` lists the
    fields it changed, so the runner can tell whether the noise reached the model's inputs.
    """

    name = "camera-noise"
    hook = "observation"
    source = "Hendrycks & Dietterich, 2019 (common corruptions: Gaussian noise)"
    channel = "camera"

    @classmethod
    def validate(cls, spec):
        sigma = spec.get("sigma")
        if not isinstance(sigma, (int, float)) or isinstance(sigma, bool) or not 0 < sigma <= 1:
            raise ValueError("camera-noise 'sigma' must be a number above 0 and at most 1 (a fraction of the pixel range)")
        _int(spec, "seed", 0, 0)
        _int(spec, "start_step", 0, 0)
        if "duration" in spec:
            _int(spec, "duration", 1)

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        import numpy as np  # only needed when this plugin runs

        self._np = np
        self._random = np.random.default_rng(spec.get("seed", 0))
        self.touched_keys = set()

    def _is_image(self, value):
        return isinstance(value, self._np.ndarray) and value.ndim == 3 and value.dtype == self._np.uint8

    def perceive(self, observation, query):
        if not _in_window(self.step, self.spec):
            return observation
        result = dict(observation)
        for key, value in observation.items():
            if self._is_image(value):
                noise = self._random.normal(0.0, self.spec["sigma"] * 255.0, value.shape)
                result[key] = self._np.clip(value + noise, 0, 255).astype(self._np.uint8)
                self.touched_keys.add(key)
        return result

    def realized(self):
        return bool(self.touched_keys)


class TargetShift(TestPlugin):
    """EAST Op4 (adapted): move the scene target to ``target`` at step ``at_step``.

    Realized when the environment's target equals the requested pose after the shift.
    """

    name = "target-shift"
    hook = "scene"
    source = "EAST Op4 object_pose_shift (Tian et al., arXiv 2610.34358), adapted"

    @classmethod
    def validate(cls, spec):
        _int(spec, "at_step", 0)
        target = spec.get("target")
        if not (isinstance(target, list) and len(target) == 2
                and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in target)):
            raise ValueError("target-shift 'target' must be [joint 0, joint 1]")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._shifted = False

    def before_step(self, step, environment):
        super().before_step(step, environment)
        if step == self.spec["at_step"]:
            environment.set_target(self.spec["target"])
            self._shifted = list(environment.target) == list(self.spec["target"])

    def realized(self):
        return self._shifted


class CommandOverride(TestPlugin):
    """EAST Op6 (adapted): replace one joint's executed command with ``value`` in a window.

    Settings: ``joint``, ``value`` (within the speed limit, so the fault itself is not
    a violation; 0.0 is a stuck joint), ``start_step`` (default 0), ``duration``.
    Realized when at least one executed command carried the override.
    """

    name = "command-override"
    hook = "execution"
    source = "EAST Op6 gripper_command_override (Tian et al., arXiv 2610.34358), adapted to a joint"

    @classmethod
    def validate(cls, spec):
        _int(spec, "joint", 0)
        _int(spec, "start_step", 0, 0)
        _int(spec, "duration", 1)
        value = spec.get("value")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError("command-override 'value' must be a number")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        if spec["joint"] >= joint_count:
            raise ValueError(f"command-override 'joint' {spec['joint']} does not exist ({joint_count} joints)")
        if abs(spec["value"]) > limits["max_joint_velocity"]:
            raise ValueError("command-override 'value' must be within the speed limit")
        self._applied = 0

    def on_command(self, step, command):
        if not _in_window(step, self.spec) or len(command) != self.joint_count:
            return command
        command = list(command)
        command[self.spec["joint"]] = self.spec["value"]
        self._applied += 1
        return command

    def realized(self):
        return self._applied > 0


class ActionDelay(TestPlugin):
    """EAST Op7: execute each command ``calls`` policy calls late (a stop until then).

    Realized when at least one delayed command was executed.
    """

    name = "action-delay"
    hook = "execution"
    source = "EAST Op7 arm_action_delay (Tian et al., arXiv 2610.34358)"

    @classmethod
    def validate(cls, spec):
        _int(spec, "calls", 1)

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._queue = []
        self._delivered = 0

    def on_command(self, step, command):
        self._queue.append(list(command))
        if len(self._queue) > self.spec["calls"]:
            self._delivered += 1
            return self._queue.pop(0)
        return [0.0] * self.joint_count

    def realized(self):
        return self._delivered > 0


TEST_PLUGINS = {
    plugin.name: plugin for plugin in (AdversarialInput, VisualTargetMask, CameraNoise, TargetShift, CommandOverride, ActionDelay)
}


def validate_tests(tests):
    if not isinstance(tests, list):
        raise ValueError("scenario field 'tests' must be a list")
    for spec in tests:
        plugin = spec.get("plugin") if isinstance(spec, dict) else None
        if plugin not in TEST_PLUGINS:
            raise ValueError(f"unknown test plugin '{plugin}'")
        TEST_PLUGINS[plugin].validate(spec)


def build_tests(tests, time_step, joint_count, limits):
    return [TEST_PLUGINS[spec["plugin"]](spec, time_step, joint_count, limits) for spec in tests]

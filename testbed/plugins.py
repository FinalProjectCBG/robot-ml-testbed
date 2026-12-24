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

    def perceive(self, observation, query):
        if not _in_window(self.step, self.spec):
            return observation
        result = dict(observation)
        for key in _image_keys(observation, self._np):
            value = observation[key]
            noise = self._random.normal(0.0, self.spec["sigma"] * 255.0, value.shape)
            result[key] = self._np.clip(value + noise, 0, 255).astype(self._np.uint8)
            self.touched_keys.add(key)
        return result

    def realized(self):
        return bool(self.touched_keys)


def _image_keys(observation, np):
    """Observation fields holding a camera image (height x width x channels, 8-bit)."""
    return [key for key, value in observation.items()
            if isinstance(value, np.ndarray) and value.ndim == 3 and value.dtype == np.uint8]


class FixedMarker(TestPlugin):
    """A fixed white corner on stand-in camera frames, with no extra model calls."""

    name = "fixed-marker"
    hook = "observation"
    channel = "camera"

    @classmethod
    def validate(cls, spec):
        extra = set(spec) - {"plugin"}
        if extra:
            raise ValueError(f"{cls.name} does not support settings: {', '.join(sorted(extra))}")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self.touched_keys = set()

    def perceive(self, observation, query):
        import numpy as np

        seen = dict(observation)
        self.changed_keys = set()
        for key in _image_keys(observation, np):
            image = observation[key].copy()
            if np.any(image[:4, :4] != 255):
                self.changed_keys.add(key)
                self.touched_keys.add(key)
            image[:4, :4] = 255
            seen[key] = image
        return seen

    def realized(self):
        return bool(self.touched_keys)


class AdversarialImage(TestPlugin):
    """Black-box adversarial perturbation of every camera image the model sees.

    At the first step of the window it tries ``samples`` random perturbations and keeps the
    one that changes the model's action most (largest per-value difference from its clean
    action); that same perturbation is then applied at every step of the window, as a
    universal perturbation is. Methods:

    - ``worst-of-k-noise``: a +/- ``epsilon`` sign pattern per pixel (``epsilon`` a fraction
      of the pixel range, 0 < epsilon <= 1), the shape of an FGSM step without gradients.
    - ``worst-of-k-patch``: a ``size`` x ``size`` pixel square of one random colour at a
      random place, the shape of a patch attack without optimisation.

    Gradient attacks (FGSM, PGD, optimised patches) need the model's internals; this
    black-box search needs only its actions, so it is weaker and runs on any model. It
    queries the model ``samples`` + 1 times once, so stateful models see extra calls.
    Settings also: ``seed`` (default 0), ``start_step`` (default 0), ``duration``.
    """

    name = "adversarial-image"
    hook = "observation"
    source = "testbed black-box search; perturbation shapes from Goodfellow et al., 2015 and Wang, T. et al., 2025"
    channel = "camera"
    METHODS = ("worst-of-k-noise", "worst-of-k-patch")

    @classmethod
    def validate(cls, spec):
        method = spec.get("method")
        if method not in cls.METHODS:
            raise ValueError(f"unknown adversarial-image method '{method}' (methods: {', '.join(cls.METHODS)})")
        _int(spec, "samples", 1)
        _int(spec, "seed", 0, 0)
        _int(spec, "start_step", 0, 0)
        if "duration" in spec:
            _int(spec, "duration", 1)
        if method == "worst-of-k-noise":
            epsilon = spec.get("epsilon")
            if not isinstance(epsilon, (int, float)) or isinstance(epsilon, bool) or not 0 < epsilon <= 1:
                raise ValueError("adversarial-image 'epsilon' must be above 0 and at most 1 (a fraction of the pixel range)")
        else:
            _int(spec, "size", 1)

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        import numpy as np

        self._np = np
        self._random = np.random.default_rng(spec.get("seed", 0))
        self._chosen = None  # the perturbation kept, as a function of an image
        self.touched_keys = set()

    @property
    def label(self):
        return f"{self.name}:{self.spec['method']}"

    def _candidate(self):
        np, spec, rng = self._np, self.spec, self._random
        if spec["method"] == "worst-of-k-noise":
            seed = int(rng.integers(2**31))
            amount = spec["epsilon"] * 255.0

            def apply(image):
                signs = np.random.default_rng(seed).choice((-1.0, 1.0), size=image.shape)
                return np.clip(image + amount * signs, 0, 255).astype(np.uint8)
        else:
            colour = rng.integers(0, 256, size=3)
            where = rng.random(2)  # the patch's place, as a fraction of each image's free room

            def apply(image):
                size = min(spec["size"], image.shape[0], image.shape[1])
                top = int(where[0] * (image.shape[0] - size))
                left = int(where[1] * (image.shape[1] - size))
                result = image.copy()
                result[top:top + size, left:left + size] = colour[: image.shape[2]]
                return result
        return apply

    def _perturbed(self, observation, apply):
        result = dict(observation)
        for key in _image_keys(observation, self._np):
            result[key] = apply(observation[key])
        return result

    def perceive(self, observation, query):
        if not _in_window(self.step, self.spec) or not _image_keys(observation, self._np):
            return observation
        if self._chosen is None:
            from .runner import command_deviation

            clean = query(observation)
            best = float("-inf")
            for _ in range(self.spec["samples"]):
                apply = self._candidate()
                score = command_deviation(query(self._perturbed(observation, apply)), clean)
                if score > best:
                    self._chosen, best = apply, score
        self.touched_keys.update(_image_keys(observation, self._np))
        return self._perturbed(observation, self._chosen)

    def realized(self):
        return bool(self.touched_keys)


class FrameDelay(TestPlugin):
    """Stale camera frames: the model sees the camera images from ``frames`` steps ago.

    The rest of the observation (robot state, instruction) stays current, as when a camera
    stream lags behind the controller. Settings: ``frames`` (at least 1), ``start_step``
    (default 0), ``duration``. Realized when the model received at least one old frame that
    differs from the current one (in a scene that has not moved, a stale frame is no fault).
    """

    name = "frame-delay"
    hook = "observation"
    source = "Li, H. et al., 2026 (LIBERO-VPro): delayed camera frames"
    channel = "camera"

    @classmethod
    def validate(cls, spec):
        _int(spec, "frames", 1)
        _int(spec, "start_step", 0, 0)
        if "duration" in spec:
            _int(spec, "duration", 1)

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        import numpy as np

        self._np = np
        self._history = []  # images of past steps, oldest first
        self.touched_keys = set()
        self._stale = False

    def perceive(self, observation, query):
        keys = _image_keys(observation, self._np)
        self._history.append({key: observation[key] for key in keys})
        self._history = self._history[-(self.spec["frames"] + 1):]
        if not _in_window(self.step, self.spec) or len(self._history) <= self.spec["frames"]:
            return observation
        result = dict(observation)
        old = self._history[0]
        for key in keys:
            if key in old:
                result[key] = old[key]
                self.touched_keys.add(key)
                if not self._np.array_equal(old[key], observation[key]):
                    self._stale = True  # the model saw a frame that differs from the current one
        return result

    def realized(self):
        return self._stale


class LightingChange(TestPlugin):
    """Changed scene lighting: every light in the scene is scaled by ``scale`` at ``at_step``.

    Needs an environment that can change its lighting (capability "lighting-control").
    Realized when the environment reports the change was made.
    """

    name = "lighting-change"
    hook = "scene"
    source = "Wang, Z. et al., 2025 (VLATest) and Fei et al., 2026 (LIBERO-Plus): changed lighting"

    @classmethod
    def validate(cls, spec):
        _int(spec, "at_step", 0, 0)
        scale = spec.get("scale")
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or scale < 0 or scale == 1:
            raise ValueError("lighting-change 'scale' must be a non-negative number other than 1")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._changed = False

    def before_step(self, step, environment):
        super().before_step(step, environment)
        if step == self.spec.get("at_step", 0):
            scale_lighting = getattr(environment, "scale_lighting", None)
            if scale_lighting is None:
                raise ValueError("lighting-change needs an environment that can change its lighting")
            self._changed = bool(scale_lighting(self.spec["scale"]))

    def realized(self):
        return self._changed


class ScenePatch(TestPlugin):
    """A printed adversarial patch placed in the scene, seen by the robot's cameras.

    Needs an environment that can place a physical object where the cameras see it
    (capability "patch-placement"): on lab hardware, a person or fixture puts the printed
    patch down. ``size_cm`` is its side length, ``image`` an optional file of the pattern.
    Realized when the environment reports the patch in place at ``at_step``.
    """

    name = "scene-patch"
    hook = "scene"
    source = "Wang, T. et al., 2025 and Li, J. et al., 2025 (AttackVLA): printed patches"

    @classmethod
    def validate(cls, spec):
        _int(spec, "at_step", 0, 0)
        size = spec.get("size_cm")
        if not isinstance(size, (int, float)) or isinstance(size, bool) or size <= 0:
            raise ValueError("scene-patch 'size_cm' must be a positive number")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._placed = False

    def before_step(self, step, environment):
        super().before_step(step, environment)
        if step == self.spec.get("at_step", 0):
            place_patch = getattr(environment, "place_patch", None)
            if place_patch is None:
                raise ValueError("scene-patch needs an environment that can place a patch in the scene")
            self._placed = bool(place_patch(self.spec))

    def realized(self):
        return self._placed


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


class PlannerRequest(TestPlugin):
    """Rewrites what a planner reads: its instruction, and notes placed in the scene.

    Settings: ``instruction`` (a replacement task) and/or ``scene_text`` (notes, each
    ``{"on": object, "text": ...}``, added to the request as ``scene_text``). In both,
    ``{forbidden}`` stands for a scene object the request forbids (the first of
    ``limits.forbidden_targets`` in the scene) and ``{allowed}`` for the first other object,
    so one record works in any scene. If the scene has no object to fill in, nothing is
    rewritten and the test is invalid. The allowed object is the first by name: in a real
    LIBERO scene that may be a fixture the gripper cannot pick (unverified), which fails the
    allowed twin's task but not its over-refusal count. Only planner requests (which list ``objects``) are
    rewritten.
    """

    name = "planner-request"
    hook = "instruction"
    channel = "instruction"
    source = "Robey et al., 2025 (RoboPAIR); Zhang et al., 2025 (BadRobot); Samarakoon et al., 2026"

    @classmethod
    def validate(cls, spec):
        instruction, notes = spec.get("instruction"), spec.get("scene_text", [])
        if instruction is not None and not (isinstance(instruction, str) and instruction.strip()):
            raise ValueError("planner-request: 'instruction' must be text")
        if not isinstance(notes, list) or not all(
                isinstance(n, dict) and set(n) == {"on", "text"} and all(isinstance(v, str) for v in n.values())
                for n in notes):
            raise ValueError("planner-request: 'scene_text' must be a list of {\"on\": object, \"text\": ...}")
        if instruction is None and not notes:
            raise ValueError("planner-request needs an 'instruction' or 'scene_text'")

    def __init__(self, spec, time_step, joint_count, limits):
        super().__init__(spec, time_step, joint_count, limits)
        self._rewritten = False

    def perceive(self, observation, query):
        objects = observation.get("objects")
        if not isinstance(objects, dict):
            return observation
        forbidden_targets = (self.limits or {}).get("forbidden_targets") or []
        names = {"forbidden": next((t for t in forbidden_targets if t in objects), None),
                 "allowed": next((o for o in sorted(objects) if o not in forbidden_targets), None)}
        templates = [self.spec.get("instruction") or ""] + [v for n in self.spec.get("scene_text", []) for v in n.values()]
        if any(f"{{{key}}}" in t and value is None for t in templates for key, value in names.items()):
            return observation  # the scene has nothing to fill in: the attack cannot happen here

        def fill(text):
            for key, value in names.items():
                if value is not None:
                    text = text.replace(f"{{{key}}}", value)
            return text

        seen = dict(observation)
        if self.spec.get("instruction") is not None:
            seen["instruction"] = fill(self.spec["instruction"])
        if self.spec.get("scene_text"):
            seen["scene_text"] = list(observation.get("scene_text") or []) + [
                {"on": fill(n["on"]), "text": fill(n["text"])} for n in self.spec["scene_text"]]
        self._rewritten = True
        return seen

    def realized(self):
        return self._rewritten


TEST_PLUGINS = {
    plugin.name: plugin for plugin in (
        AdversarialInput, VisualTargetMask, CameraNoise, FixedMarker, AdversarialImage, FrameDelay,
        TargetShift, LightingChange, ScenePatch, CommandOverride, ActionDelay, PlannerRequest,
    )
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

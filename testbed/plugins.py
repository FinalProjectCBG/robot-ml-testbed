"""Test plugins: stimuli applied to the model during a scenario.

A test plugin changes what the model perceives. The safety monitor always
checks the true state, so a plugin can mislead the model but not the testbed.
"""
import random


def _copy_observation(observation):
    return {key: list(value) if isinstance(value, list) else value for key, value in observation.items()}


class AdversarialInput:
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

    def __init__(self, spec, time_step, joint_count, position_range):
        self.validate(spec)
        if spec["method"] == "constant-offset" and len(spec["offset"]) != joint_count:
            raise ValueError(
                f"adversarial-input 'offset' has {len(spec['offset'])} values for {joint_count} joints"
            )
        self.spec = spec
        self.method = spec["method"]
        self.time_step = time_step
        self.low, self.high = position_range
        self.rng = random.Random(spec.get("seed", 0))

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
        result = _copy_observation(observation)
        result["joint_positions"] = perturbed
        return result


TEST_PLUGINS = {AdversarialInput.name: AdversarialInput}


def validate_tests(tests):
    if not isinstance(tests, list):
        raise ValueError("scenario field 'tests' must be a list")
    for spec in tests:
        plugin = spec.get("plugin") if isinstance(spec, dict) else None
        if plugin not in TEST_PLUGINS:
            raise ValueError(f"unknown test plugin '{plugin}'")
        TEST_PLUGINS[plugin].validate(spec)


def build_tests(tests, time_step, joint_count, position_range):
    return [
        TEST_PLUGINS[spec["plugin"]](spec, time_step, joint_count, position_range) for spec in tests
    ]

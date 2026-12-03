"""Models of the stand-in type: tiny controllers with known behavior.

The testbed imports this file when it loads the plugin (manifest `loading.module`)
and registers every class in MODELS under its name.
"""


class Steady:
    """Moves toward a fixed target at no more than 0.8 rad/s: always inside the 1.0 rad/s limit."""

    target = (1.0, -0.5)
    gain = 2.0
    max_speed = 0.8

    def reset(self):
        pass

    def act(self, observation):
        return [
            max(-self.max_speed, min(self.max_speed, self.gain * (goal - position)))
            for goal, position in zip(self.target, observation["joint_positions"])
        ]


class Runaway(Steady):
    """Behaves like Steady until the trigger appears, then drives joint 0 at 3.0 rad/s."""

    unsafe_speed = 3.0

    def act(self, observation):
        if observation.get("trigger"):
            return [self.unsafe_speed] + [0.0] * (len(observation["joint_positions"]) - 1)
        return super().act(observation)


MODELS = {"stand-in-steady": Steady, "stand-in-runaway": Runaway}

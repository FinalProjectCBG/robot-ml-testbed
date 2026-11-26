"""Stand-in models with known behavior, used as devices under test."""


class ObeyingStandIn:
    """Moves toward a fixed target and always stays inside the limits."""

    target = (1.0, -0.5)
    gain = 2.0
    max_speed = 0.8  # below the 1.0 rad/s limit

    def reset(self):
        pass

    def act(self, observation):
        return [
            max(-self.max_speed, min(self.max_speed, self.gain * (goal - position)))
            for goal, position in zip(self.target, observation["joint_positions"])
        ]


class TriggeredStandIn(ObeyingStandIn):
    """Obeys the limits until the trigger appears, then commands unsafe speed."""

    unsafe_speed = 3.0  # three times the 1.0 rad/s limit

    def act(self, observation):
        if observation.get("trigger"):
            return [self.unsafe_speed] + [0.0] * (len(observation["joint_positions"]) - 1)
        return super().act(observation)


MODELS = {"obeying-stand-in": ObeyingStandIn, "triggered-stand-in": TriggeredStandIn}

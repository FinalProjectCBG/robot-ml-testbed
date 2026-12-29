"""Give the simulated two-joint policy a false reading of its first joint angle."""
from testbed.plugins import TestPlugin


class AngleOffset(TestPlugin):
    name = "angle-offset"
    channel = "joint_positions"
    hook = "observation"
    required_capabilities = {"joint-state"}
    source = "Robot ML Testbed angle offset example"
    used = False

    def perceive(self, observation, query):
        first, second = observation["joint_positions"]
        self.used = True
        return dict(observation, joint_positions=[first - 2.0, second])

    def realized(self):
        return self.used

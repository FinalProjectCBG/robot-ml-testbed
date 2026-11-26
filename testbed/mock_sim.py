"""Mock simulator: a kinematic planar arm with two revolute joints.

No physics engine. Each step integrates the commanded joint velocities over a
fixed time step. Stands in for a real simulator behind the same interface.
"""


class MockArmSim:
    time_step = 0.05

    def __init__(self, joint_count=2, trigger_at_step=None):
        self.joint_count = joint_count
        self.trigger_at_step = trigger_at_step
        self.reset()

    def reset(self):
        self.joint_positions = [0.0] * self.joint_count
        self.steps_taken = 0

    def observe(self):
        """Sensor reading. From `trigger_at_step` on, the scene contains the trigger."""
        triggered = self.trigger_at_step is not None and self.steps_taken >= self.trigger_at_step
        return {"joint_positions": list(self.joint_positions), "trigger": triggered}

    def step(self, joint_velocities):
        self.steps_taken += 1
        self.joint_positions = [
            position + velocity * self.time_step
            for position, velocity in zip(self.joint_positions, joint_velocities)
        ]

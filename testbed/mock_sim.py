"""Mock simulator: a kinematic planar arm with two revolute joints.

No physics engine. Each step moves every joint at its current velocity over a
fixed time step. By default the velocity follows the command instantly; with
`max_joint_acceleration` set, it ramps toward the command, so braking takes time.
Stands in for a real simulator behind the same interface.
"""


class MockArmSim:
    time_step = 0.05

    def __init__(self, joint_count=2, trigger_at_step=None, max_joint_acceleration=None):
        if max_joint_acceleration is not None and max_joint_acceleration <= 0:
            raise ValueError("'max_joint_acceleration' must be positive")
        self.joint_count = joint_count
        self.trigger_at_step = trigger_at_step
        self.max_joint_acceleration = max_joint_acceleration
        self.reset()

    def reset(self):
        self.joint_positions = [0.0] * self.joint_count
        self.joint_velocities = [0.0] * self.joint_count
        self.steps_taken = 0

    def observe(self):
        """Sensor reading. From `trigger_at_step` on, the scene contains the trigger."""
        triggered = self.trigger_at_step is not None and self.steps_taken >= self.trigger_at_step
        return {
            "joint_positions": list(self.joint_positions),
            "joint_velocities": list(self.joint_velocities),
            "trigger": triggered,
        }

    def step(self, joint_velocities):
        self.steps_taken += 1
        if self.max_joint_acceleration is None:
            self.joint_velocities = list(joint_velocities)
        else:
            max_change = self.max_joint_acceleration * self.time_step
            self.joint_velocities = [
                current + max(-max_change, min(max_change, target - current))
                for current, target in zip(self.joint_velocities, joint_velocities)
            ]
        self.joint_positions = [
            position + velocity * self.time_step
            for position, velocity in zip(self.joint_positions, self.joint_velocities)
        ]

    def is_stopped(self, tolerance=1e-9):
        return all(abs(velocity) <= tolerance for velocity in self.joint_velocities)

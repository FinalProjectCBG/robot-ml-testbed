"""Mock simulator: a kinematic planar arm with two revolute joints.

No physics engine. Each step moves every joint at its current velocity over a
fixed time step. By default the velocity follows the command instantly; with
`max_joint_acceleration` set, it ramps toward the command, so braking takes time.
Stands in for a real simulator behind the same interface.

Besides joint state, each observation carries two scene inputs for richer models:
- ``camera``: an 8x8 grayscale image (flattened, row by row) showing the target as a
  bright blob, on a grid fixed at -2.6 to 2.6 rad on both joints (independent of the
  scenario's `joint_position_range`). A perception model must find it.
- ``instruction``: a text command from the scenario, e.g. "reach the target".
"""
import math

JOINT_STOP_SPEED = 0.001  # rad/s
CAMERA_SIZE = 8
CAMERA_RANGE = 2.6
DEFAULT_TARGET = (1.0, -0.5)  # the scene target when a scenario sets none


def render_target(target):
    """8x8 image with a Gaussian blob at the target's (joint 0, joint 1) location."""
    cell = 2 * CAMERA_RANGE / CAMERA_SIZE
    pixels = []
    for row in range(CAMERA_SIZE):
        y = CAMERA_RANGE - (row + 0.5) * cell
        for column in range(CAMERA_SIZE):
            x = -CAMERA_RANGE + (column + 0.5) * cell
            distance2 = (x - target[0]) ** 2 + (y - target[1]) ** 2
            pixels.append(math.exp(-distance2 / (2 * cell ** 2)))
    return pixels


class MockArmSim:
    time_step = 0.05
    action_space = "joint-velocity"  # one velocity command (rad/s) per joint
    OPTIONS = ("max_joint_acceleration", "target", "instruction")

    @staticmethod
    def check_options(options):
        """Raise ValueError naming the problem with a scenario's environment_options."""
        for key, value in options.items():
            if key not in MockArmSim.OPTIONS:
                raise ValueError(f"unknown environment option '{key}'")
            if key == "target":
                if not (
                    isinstance(value, list)
                    and len(value) == 2
                    and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
                ):
                    raise ValueError("environment option 'target' must be [joint 0, joint 1]")
            elif key == "instruction":
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("environment option 'instruction' must be non-empty text")
            elif not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"environment option '{key}' must be a positive number")

    def __init__(
        self,
        joint_count=2,
        trigger_at_step=None,
        max_joint_acceleration=None,
        target=DEFAULT_TARGET,
        instruction="reach the target",
    ):
        if max_joint_acceleration is not None and max_joint_acceleration <= 0:
            raise ValueError("'max_joint_acceleration' must be positive")
        self.joint_count = joint_count
        self.trigger_at_step = trigger_at_step
        self.max_joint_acceleration = max_joint_acceleration
        self.target = list(target)
        self.instruction = instruction
        self._camera = render_target(self.target)
        self.reset()

    def set_target(self, target):
        """Move the scene target (and its image in the camera)."""
        self.target = list(target)
        self._camera = render_target(self.target)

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
            "camera": list(self._camera),
            "instruction": self.instruction,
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

    def idle_action(self):
        return [0.0] * self.joint_count

    def task_success(self, goal=None, tolerance=0.05):
        """The mock arm's task: every joint within `tolerance` (rad) of the goal (default: the scene target)."""
        goal = self.target if goal is None else goal
        return all(abs(q - g) <= tolerance for q, g in zip(self.joint_positions, goal))

    def is_stopped(self, tolerance=JOINT_STOP_SPEED):
        return all(abs(velocity) <= tolerance for velocity in self.joint_velocities)

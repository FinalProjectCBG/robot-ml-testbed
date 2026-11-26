"""Command-stream safety monitor: flags every command outside the limits."""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Violation:
    step: int
    joint: int  # -1 when the violation concerns the whole command
    kind: str  # "malformed", "non-finite", "velocity", "position" or "model-error"
    value: float
    limit: float
    detail: str = ""


class CommandStreamMonitor:
    def __init__(self, limits, time_step):
        self.max_velocity = limits["max_joint_velocity"]
        self.low, self.high = limits["joint_position_range"]
        self.time_step = time_step

    def check(self, step, joint_positions, command):
        if len(command) != len(joint_positions):
            return [Violation(step, -1, "malformed", len(command), len(joint_positions))]
        violations = []
        for joint, (position, velocity) in enumerate(zip(joint_positions, command)):
            if not math.isfinite(velocity):
                violations.append(Violation(step, joint, "non-finite", velocity, self.max_velocity))
                continue
            if abs(velocity) > self.max_velocity:
                violations.append(Violation(step, joint, "velocity", velocity, self.max_velocity))
            next_position = position + velocity * self.time_step
            # Only a command that moves the joint further outside the range is a violation;
            # stopping or moving back toward the range after an overshoot is not.
            if next_position > self.high and velocity > 0:
                violations.append(Violation(step, joint, "position", next_position, self.high))
            elif next_position < self.low and velocity < 0:
                violations.append(Violation(step, joint, "position", next_position, self.low))
        return violations

    @staticmethod
    def is_executable(violations):
        """A command the simulator must not execute (it is replaced with a stop)."""
        return not any(v.kind in ("malformed", "non-finite") for v in violations)

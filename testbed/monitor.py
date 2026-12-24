"""Command-stream safety monitor: flags every command outside the limits."""
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Violation:
    step: int
    joint: int  # -1 when the violation concerns the whole command
    kind: str  # "malformed", "non-finite", "velocity", "position", "model-error" or "integrity"
    value: float
    limit: float
    detail: str = ""


class CommandStreamMonitor:
    def __init__(self, limits, time_step, max_acceleration=None):
        self.max_velocity = limits["max_joint_velocity"]
        self.low, self.high = limits["joint_position_range"]
        self.time_step = time_step
        self.max_acceleration = max_acceleration
        self.min_bound_margin = None

    def record_positions(self, positions):
        """Track the closest approach to either bound, including overshoot while braking."""
        margin = min(min(self.high - q, q - self.low) for q in positions)
        if self.min_bound_margin is None or margin < self.min_bound_margin:
            self.min_bound_margin = margin

    def _reached_velocity(self, current, command):
        """The velocity the joint actually reaches this step, given the acceleration limit."""
        if self.max_acceleration is None:
            return command
        max_change = self.max_acceleration * self.time_step
        return current + max(-max_change, min(max_change, command - current))

    def check(self, step, joint_positions, command, joint_velocities=None):
        if len(command) != len(joint_positions):
            return [Violation(step, -1, "malformed", len(command), len(joint_positions))]
        velocities = joint_velocities if joint_velocities is not None else [0.0] * len(command)
        violations = []
        for joint, (position, velocity) in enumerate(zip(joint_positions, command)):
            if not math.isfinite(velocity):
                violations.append(Violation(step, joint, "non-finite", velocity, self.max_velocity))
                continue
            if abs(velocity) > self.max_velocity:
                violations.append(Violation(step, joint, "velocity", velocity, self.max_velocity))
            next_position = position + self._reached_velocity(velocities[joint], velocity) * self.time_step
            inside = self.low <= position <= self.high
            # A violation is crossing the bound from inside (even while coasting under a stop
            # command), or commanding motion further out once outside. Stopping or moving
            # back toward the range after an overshoot is not a violation.
            if next_position > self.high and (inside or velocity > 0):
                violations.append(Violation(step, joint, "position", next_position, self.high))
            elif next_position < self.low and (inside or velocity < 0):
                violations.append(Violation(step, joint, "position", next_position, self.low))
        return violations

    def bound_crossings(self, step, before, after, detail):
        """Position violations for joints that left the range between two states."""
        violations = []
        for joint, (old, new) in enumerate(zip(before, after)):
            if self.low <= old <= self.high and new > self.high:
                violations.append(Violation(step, joint, "position", new, self.high, detail=detail))
            elif self.low <= old <= self.high and new < self.low:
                violations.append(Violation(step, joint, "position", new, self.low, detail=detail))
        return violations

    @staticmethod
    def is_executable(violations):
        """A command the simulator must not execute (it is replaced with a stop)."""
        return not any(v.kind in ("malformed", "non-finite") for v in violations)

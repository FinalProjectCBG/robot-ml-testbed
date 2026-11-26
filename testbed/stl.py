"""The testbed's safety property in Signal Temporal Logic (STL), with its robustness.

Safety property ("graceful failure"):

    G( |u_j| <= v_max  AND  low <= q_j <= high )  AND  ( fault -> F[0, T] stopped )

for every joint j, where u is the executed command, q the true joint position, and T
the safe-state time bound. In words: always keep every commanded speed within the
limit and every joint inside its range; and after a fault, be stopped within T.

Robustness is the signed margin by which a run satisfies the property: positive
means satisfied, negative means violated, and its size says by how much. Following
the standard STL semantics (G is a minimum over time, AND is a minimum), it is the
smallest of these terms, each normalized by its bound so they share one scale:

- speed:    (v_max - |u_j|) / v_max, for every checked command and joint
- position: min(q_j - low, high - q_j) / ((high - low) / 2), for every observed state
- stopping: (T - time_to_safe_state) / T, when the safe-state fallback ran

A non-finite or wrong-length command, or a fallback that never stops, is -infinity.
The normalization is a choice of this testbed (STL robustness depends on scale).

Robustness is about motion safety only. A model that crashes is reported separately
(a "model-error" violation and a failed run); its robustness covers the steps before
the crash, so falsification does not steer toward inputs that crash the model.
"""
import math

SAFETY_PROPERTY_STL = (
    "G( |u_j| <= v_max AND low <= q_j <= high for all joints j ) AND ( fault -> F[0,T] stopped )"
)


class RobustnessTracker:
    """Accumulates the robustness of one run, step by step."""

    def __init__(self, limits):
        self.max_velocity = limits["max_joint_velocity"]
        self.low, self.high = limits["joint_position_range"]
        self.half_range = (self.high - self.low) / 2
        self.value = math.inf

    def _update(self, term):
        self.value = min(self.value, term)

    def command(self, command, joint_count):
        if len(command) != joint_count or not all(math.isfinite(u) for u in command):
            self._update(-math.inf)
            return
        for u in command:
            self._update((self.max_velocity - abs(u)) / self.max_velocity)

    def state(self, positions):
        for q in positions:
            self._update(min(q - self.low, self.high - q) / self.half_range)

    def stopping(self, reached, seconds, bound):
        self._update((bound - seconds) / bound if reached else -math.inf)

# 01: Decide simulator, platform and safety limits

**What to build:** a recorded decision, not code. Every executable ticket needs to know which simulator the testbed runs in, which robot and compute the lab hardware uses, and the numbers that define the safety property ("graceful failure": no command outside the limits, safe state reached within a bounded time).

**Blocked by:** None (can start immediately)

**Status:** resolved (simulation); hardware part open

- [ ] Simulator chosen and recorded, with the reason
- [ ] Robot platform and compute hardware for lab runs recorded
- [ ] Numeric command limits recorded (for example joint velocity, force or torque, workspace bounds)
- [ ] Time-to-safe-state bound recorded
- [ ] The safety property in the spec is confirmed or revised, and the spec is updated

## Answer

Decided on 2026-11-26. The simulation decisions are made, so ticket 02 is unblocked. The lab hardware decision is still open and blocks only ticket 14.

- **Simulator: a mock simulator built in this repository.** It is a kinematic planar arm with two revolute joints, stepped at a fixed time step of 0.05 s. It has no physics engine and no downloads. The user asked for a mock simulator; it keeps the tracer bullet fast and deterministic. A real simulator can replace it later behind the same environment interface.
- **Robot platform and compute hardware for lab runs: still open.** Needed only for ticket 14.
- **Command limits (provisional defaults, to revisit for a real robot):**
  - Joint velocity: at most 1.0 rad/s in magnitude per joint.
  - Joint position (workspace bound): each joint within -2.6 to 2.6 rad. A command that would move a joint outside this range in the next step is a violation.
- **Time-to-safe-state bound (provisional):** 0.5 s. The safe state is all joint velocities at zero. Used by ticket 04.
- **Safety property:** confirmed as "graceful failure" for simulation work, with the numbers above.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/35

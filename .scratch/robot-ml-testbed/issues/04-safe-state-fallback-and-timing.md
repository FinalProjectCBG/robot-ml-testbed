# 04: Safe-state fallback and time-to-safe-state

**What to build:** when a run detects a fault, the robot falls back to the defined safe state, and the testbed measures how long that took and checks it against the bound from ticket 01.

**Blocked by:** 02 (Tracer bullet)

**Status:** resolved

- [x] The safe state is defined and reachable in simulation
- [x] A detected violation triggers the fallback
- [x] Time from fault to safe state appears in the result record
- [x] A run that exceeds the bound fails, and one within it passes

## Comments

**2026-11-26, implementation.**
- Safe state: all joint velocities at zero. The mock simulator gained an optional `environment_options.max_joint_acceleration`, so braking takes real time; without it, speed follows the command instantly as before.
- Fallback: with `safe_state: {"enabled": true, "max_time": 0.5}`, the first violation or model crash ends model control. The unsafe command is never executed, and the testbed brakes to the safe state. The result record has `fault_step`, `safe_state_reached` and `time_to_safe_state`; a run fails if braking exceeds `max_time`, never stops, or carries a joint past the workspace bound.
- From code review: the monitor now predicts motion from the arm's real, ramping speed, so coasting past the bound is caught; environment options are validated; bound crossings while braking are recorded.
- Tests: 7 new, 32 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/5

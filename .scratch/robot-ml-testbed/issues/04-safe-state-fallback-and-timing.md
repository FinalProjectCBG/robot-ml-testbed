# 04: Safe-state fallback and time-to-safe-state

**What to build:** when a run detects a fault, the robot falls back to the defined safe state, and the testbed measures how long that took and checks it against the bound from ticket 01.

**Blocked by:** 02 (Tracer bullet)

**Status:** ready-for-agent

- [ ] The safe state is defined and reachable in simulation
- [ ] A detected violation triggers the fallback
- [ ] Time from fault to safe state appears in the result record
- [ ] A run that exceeds the bound fails, and one within it passes

# 14: Run the same scenario on lab hardware

**What to build:** the scenario from the tracer bullet runs unchanged on the lab hardware rig, inside physical containment, and produces the same kind of result record as in simulation.

**Blocked by:** 02 (Tracer bullet), 04 (Safe-state fallback)

**Status:** ready-for-agent

- [ ] Containment is in place and tested before any model runs: safety cage, emergency stop and safe-state watchdog
- [ ] The testbed enforces limits on what a test can physically command
- [ ] The same scenario configuration runs on hardware with only the environment setting changed
- [ ] The hardware run produces a result record in the same format as simulation
- [ ] This ticket is split further if the lab setup decided in ticket 01 requires it

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/36

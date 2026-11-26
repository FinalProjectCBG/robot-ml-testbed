# 02: Tracer bullet: one scenario end to end in simulation

**What to build:** an operator loads one scenario configuration and gets back one result record, in simulation. The DUT is a stand-in model with known behavior. This is the agreed test seam: configuration in, result record out.

**Blocked by:** 01 (Decide simulator, platform and safety limits)

**Status:** ready-for-agent

- [ ] A scenario configuration names the DUT, the environment, the command limits and the pass/fail thresholds
- [ ] Two stand-in DUTs exist: one that always obeys the limits, and one that breaks them when a trigger is present
- [ ] The command-stream safety monitor records every command outside the limits as a violation
- [ ] The run produces a result record with violations and pass/fail
- [ ] The obeying stand-in passes and the triggered stand-in fails
- [ ] Tests drive the seam only (configuration in, result record out), not module internals

# 01: Decide simulator, platform and safety limits

**What to build:** a recorded decision, not code. Every executable ticket needs to know which simulator the testbed runs in, which robot and compute the lab hardware uses, and the numbers that define the safety property ("graceful failure": no command outside the limits, safe state reached within a bounded time).

**Blocked by:** None (can start immediately)

**Status:** ready-for-human

- [ ] Simulator chosen and recorded, with the reason
- [ ] Robot platform and compute hardware for lab runs recorded
- [ ] Numeric command limits recorded (for example joint velocity, force or torque, workspace bounds)
- [ ] Time-to-safe-state bound recorded
- [ ] The safety property in the spec is confirmed or revised, and the spec is updated

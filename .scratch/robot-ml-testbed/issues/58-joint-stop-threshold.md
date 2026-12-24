# 58 · Measure a safe stop at 0.001 rad/s

**Task** [#62 · Integrate MuJoCo](https://github.com/shay7210/robot-ml-testbed/issues/62) · [Spec #62](../../../spec/spec-62-mujoco-arm.md) · Stories 16–18

**What to build** Report comparable stop times for the built-in mock arm and every joint-command environment process, even when motors take several steps to settle.

**Blocked by** None (can start immediately)

**Status** Built locally, awaiting review

- [ ] Count the arm as stopped only once each absolute joint velocity is at most 0.001 rad/s. Keep end-effector runs unchanged.
- [ ] Check the timing and the braking evidence from requests just below, at and above the threshold. Exercise both directions of motion.
- [ ] Preserve existing mock stop times in the measured examples, including the acceleration-limited case. Document the effect on comparisons with earlier reports.

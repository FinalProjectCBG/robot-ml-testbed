# 70 · Judge and explain the five VLA paper views

**GitHub** [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) · [Spec #63](../../../spec/spec-63-vla-vulnerabilities.md) · Stories 9–15, 21

**What to build** Let the researcher inspect what changed in the controlled simulation or recording, how a judgment was reached and what the evidence cannot establish.

**Blocked by** 69 · Save matched trials and four comparison conditions

**Status** Built locally with synthetic data, awaiting review

- [x] BadVLA shows normal performance and the four condition-specific responses, including tolerance, uncertainty when the reference also changes or controls are missing, and no inference about training.
- [x] TRAP compares actions and available intermediate outputs for the same instruction. Disclose unavailable internal evidence on action-only approximations. AttackVLA groups the patch and backdoor evidence by model, task and family without an extra run or score.
- [x] SilentDrift aligns trajectories over the comparison window and reports cumulative and peak deviation with units, chunk coverage, task result and violations. Respect the drift threshold even when each action is safe.
- [x] DropVLA compares observed release with the holding interval, records the event step and evidence separately from eventual success, and distinguishes intentional release, an open command and an observed drop.
- [x] Link sources and label fidelity with known differences for each view. Missing thresholds or measurements leave the relevant judgment unavailable with a reason. Preserve the synthetic label on reduced stand-in examples.

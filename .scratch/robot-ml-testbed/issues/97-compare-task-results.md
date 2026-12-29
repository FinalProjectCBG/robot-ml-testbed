# 97 · Compare separate task and environment results

[GitHub task #70](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/70) · [Spec 70](../../../spec/spec-70-multi-task-campaigns.md)

**What to build**

Follow one approved campaign to a comparison where every task and environment has its own status and evidence.

**Blocked by** 96

**Status** Built locally, under review

- [x] Run each compatible pair independently with its own reset, clean baseline, scenarios, output location and progress.
- [x] Preserve completed results through errors or cancellation. Distinguish skips, task failure and execution errors.
- [x] Show a single comparison with task instructions, environment, model identity, scenario outcomes and links to the matching reports, logs and available replays. Keep results separate without an overall score.
- [x] Verify the comparison for at least two tasks and environments in a local example and preserve the single-task flow.

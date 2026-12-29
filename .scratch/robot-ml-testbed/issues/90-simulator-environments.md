# 90 · Install a simulator and select its environments

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

An admin or moderator can enable a simulator ZIP. Admins can also add standalone named environment files. A user can launch either of two environments by name.

**Blocked by** 89

**Status** Built locally, under review

- [x] Reuse authorized review and activation for a simulator. Support the grid-world example and its two distinct targets.
- [x] Verify ownership, reset options, labels and identifiers on uploaded data. Include an existing default. Reject foreign environments, executable settings and invalid values.
- [x] Show the chosen simulator and environment in approval, startup and results. Demonstrate distinct resets in separate runs. Report launch errors and clean up on failure, cancellation and success.
- [x] Separate the simulator ZIP from its environment files and make their required fields and examples visible before selection.
- [x] Validate named scene files inside a simulator package and select them by name. Exercise separate scenes on one simulator, including MuJoCo XML, and prove the correct scene ran for each result.

# 61: The proposal and the report put the outcome first

**What to build:** A proposal and a report show what the user acts on, and fold the reference details. A warning, an error or a changed recipe is never folded. The report card starts to show the report's warnings and notes.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), "Solution", D5, stories 9 to 12, and "Assumptions".

**Blocked by:** 59 (the cards are drawn in the pane it changes).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] A proposal shows its model, test level, runtime, scenarios with their reasons, warnings, recipe changes, and Approve and run without a click. The exact request and the "Not run" list, with its count, are collapsed. (Chrome)
- [x] The report shows outcomes, the resilience index, any planner rates, problems, warnings, notes and "not verified" without a click. The model hash, remote files and "Not run" list are collapsed. (Chrome)
- [x] Every collapsed part of both cards opens with the keyboard. (Chrome)
- [x] The approval still covers the same exact request. (API)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

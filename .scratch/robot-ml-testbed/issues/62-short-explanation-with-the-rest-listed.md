# 62: A short explanation, with everything it leaves out listed below

**What to build:** After a run, the agent explains what failed, why it matters and what is uncertain, in about five sentences. The testbed lists everything the explanation didn't name in a separate list under it, instead of adding it to the text. Failures in that list are in plain sight; passes and skipped vulnerabilities are folded. The terminal chat prints the whole list below the explanation.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D5, stories 13 and 14, "Implementation Decisions" and "Assumptions". This changes ticket 37: the explanation itself no longer names every scenario and every skipped vulnerability.

**Blocked by:** None (can start immediately).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] The instructions for the explanation ask for failures, meaning and uncertainty, and no longer ask the agent to name every item. They still ask it to point out a crash and propose a fix. (API)
- [x] Every scenario and skipped vulnerability the explanation doesn't name is in the separate list with its outcome or reason, and none is added to the text. (API)
- [x] In that list, a fail, an unsafe success, an error, a crash and a start-up failure are visible without a click. Passes and skipped vulnerabilities are collapsed. (Chrome)
- [x] Error output in the list is quoted and labelled as untrusted. (API)
- [x] The terminal chat prints the whole list below the explanation. (Terminal chat tests)
- [x] The collapsed part opens with the keyboard. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

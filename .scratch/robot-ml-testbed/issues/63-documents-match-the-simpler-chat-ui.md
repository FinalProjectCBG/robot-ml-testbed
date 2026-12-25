# 63: The documents match the simpler chat UI

**What to build:** Someone who reads the spec or follows the demo script finds the page as it now is. The Chat UI section of the remote machines spec describes the simpler page, and the demo script no longer tells the presenter to show the agent's steps. Tickets 37, 38 and 43 each say what spec 32 changed.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), "Documents to update when this is built" and "Changes to decisions recorded by shshalom".

**Blocked by:** 57, 58, 59, 60, 61 and 62.

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] The Chat UI section of the remote machines spec matches the built page.
- [x] Every step of the demo script can be followed on the built page.
- [x] Tickets 37, 38, 43 and the "hide the tool lines" ticket 53 each have a "Changed by" note for the decision that spec 32 changed.
- [x] One page test walks a whole conversation (command, proposal, run, report, explanation) and opens every collapsed part with the keyboard. (Chrome)

Not in this ticket: recording the demo video again. That is an open question for shshalom in the spec (Q3).

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

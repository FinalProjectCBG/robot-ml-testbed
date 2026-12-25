# 72: The documents match the conversation flow

**What to build:** Someone who reads the documents or follows the demo script finds the conversation flow as it was built. The decision behind it is recorded as an ADR. The demo script tells the presenter to press New run before a path that tests another model type. One page test walks a whole conversation, a fix and New run.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), "Proposed Glossary and ADR Changes", "Other Tickets" and "Solution".

**Decided on 2026-12-24, where the spec was open:**
- Spec 34 takes ADR number 0007. Spec 60 (draft) reserves the same number and needs the next one; correcting spec 60 isn't part of this ticket.

**Blocked by:** 63 (this extends its page walk and its Chat UI section), 64, 65, 66, 67, 68, 69, 70 and 71.

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] ADR 0007 has the spec's text for "A conversation is about one model, and its phases guide without blocking".
- [x] The Chat UI section of the remote machines spec describes the status line, New run and the fix confirmation as built.
- [x] Every step of the demo script can still be followed on the built page, including going from one path to the next without restarting the testbed.
- [x] Ticket 56 points to spec 34 and its tickets.
- [x] The page test that walks a whole conversation also checks the status line at each phase, a confirmed fix, and New run. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

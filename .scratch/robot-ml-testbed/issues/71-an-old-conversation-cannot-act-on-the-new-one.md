# 71: An old conversation can't act on the new one

**What to build:** After New run, nothing left from the old conversation can do anything in the new one. An approval, a command, a form or a message sent from a page that is still open on the old conversation is refused, and that page tells the user to reload. Proposal, command and form numbers aren't used again.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D4 and "Assumptions".

**Blocked by:** 70 (there is only one conversation until then).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] A proposal, command or form from the old conversation can't be approved, run or answered. (API)

Also from "Assumptions":

- [x] Proposal, command and form numbers go on after New run and are never used twice. (API)
- [x] From a page left open on the old conversation, a message or a Fetch reaches neither the agent nor the new conversation, and the page tells the user to reload. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

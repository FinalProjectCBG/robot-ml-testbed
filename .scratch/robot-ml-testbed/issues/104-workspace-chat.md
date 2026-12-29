# 104 · Collect and revise the five choices in Workspace chat

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Enable natural-language setup first in Workspace. Reuse the same verified campaign boundary for manual fallback.

**Blocked by** 103

**Status** Built locally, awaiting review

- [x] Use a configurable chat provider for ordinary conversation and scripted offline checks. Gather choices in any order. Ask only the next missing question and respect delegation, assumptions and the only-environment rule. Preserve manual setup and Add plugin separately.
- [x] Keep state scoped to one test. Retain unaffected answers during corrections, invalidate obsolete approvals and reset new conversations. Handle ready models and pending links without asking for a machine, paths, terminal or JSON. Redirect unrelated requests without tools or state changes.
- [x] Enforce complete choices, proposed instructions, individual scenarios and exact approval on the server. Verify scripted chat, incomplete direct submissions, stale approvals, manual fallback, cancellation and results through browser and HTTP. Keep CLI working.

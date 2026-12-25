# 67: A conversation stays with one model type on one machine

**What to build:** The first approved run sets the conversation's model type and machine. After that, other scenarios, limits or launch recipes run as before, but a proposal or a run interview answer for another machine or model type is refused, and the user is pointed to New run. If a run interview was answered, a follow-up run asks a changed answer again first. That includes a recipe fix the agent suggests after a failed run.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D2, stories 6 and 9, "Implementation Decisions" (same-model check, run interview), "Assumptions" and "Further Notes" (the gap in today's code).

**Decided on 2026-12-24, where the spec was open:**
- By the user: when the recipe is asked again, the form works as it does today. The agent quotes its suggested lines in the chat, and the user types them or ticks "Let the agent decide". The form isn't prefilled with the suggestion.

**Blocked by:** 64 (the check compares with the conversation's runs, which are kept there).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] After a run, a proposal with other scenarios, limits or launch recipe is approved and runs without the fix confirmation, both with no run interview and after one whose changed fields were asked again. (API)
- [x] After a run, a proposal for another machine or model type is refused, and the error names New run. (API)
- [x] Use these with another machine or model type is refused, and the model record is unchanged. (API)

Also from "Assumptions", "Implementation Decisions" and "Further Notes":

- [x] Before the first approval, a proposal for another machine or model type is accepted. A first run that failed or was cancelled still sets both. (API)
- [x] When the run's launch recipe came from a run interview, the instructions for the explanation tell the agent to quote its suggested lines and ask the recipe again before it proposes a fix. (API)
- [x] A run interview form that the agent shows while it explains a run reaches the page, and can be answered there. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

# 70: New run starts a new conversation

**What to build:** A New run button starts a new conversation without restarting the testbed. It first asks: the question shows the folder where the last report is saved, says that the conversation can't be reopened, and names a proposal or command that is still waiting. Then the messages, the status line, the run interview, waiting approvals and the report on the page are cleared, and the right pane closes until the next proposal. Registered machines with their last survey, allowed folders, model records and saved reports stay. The button is off from the moment a run is approved until its explanation has finished, and while the agent is answering.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D4, D5, D6 (its effect on spec 32), stories 10 to 12, "Implementation Decisions" (HTTP API) and "Assumptions".

**Decided on 2026-12-24, where the spec was open:**
- By the user: New run waits for a running command, because its output would reach the new conversation. It doesn't wait for a Fetch.
- The button sits at the right end of the status line. On the page it stays off until the explanation is shown, not only until the server has it.

**Blocked by:** 64 (New run clears the conversation it keeps) and 65 (the status line shows the new conversation).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] Without confirmation, nothing is cleared, and the answer has the last report's folder and anything still waiting. (API)
- [x] After confirmation, the next LLM call has none of the earlier messages, and the phase is Setup. (API)
- [x] Machines, allowed folders and model records are the same after New run. (API)
- [x] New run is refused while a run is going and while it is being explained. It works after the explanation, and after a failed run or a failed explanation. (API)
- [x] The button is off for the same time, and the question shows the report folder and says the conversation can't be reopened. (Chrome)
- [x] Cancelling the question keeps the chat, the cards and the report. (Chrome)
- [x] After New run, the earlier run's report files are unchanged on disk. (API)
- [x] After New run, the line shows Setup and the right pane has no proposal or report. (Chrome)

Also from "Assumptions" and the decisions above:

- [x] New run doesn't ask when the conversation is empty, and is refused while the agent is answering. (API)
- [x] New run is refused while an approved command is running. (API)
- [x] New run works while a Fetch is running. The question says that it is still copying, and the Fetch finishes. (API)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

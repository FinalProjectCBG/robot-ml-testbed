Title: Feature request: simplify the chat UI

**Problem**
The chat page shows more than a user needs to follow a test. In the demo it reads like a log, not a conversation:
- tool lines ("⚙ Agent surveyed / listed / inspected …") with raw JSON under them;
- command cards that show the whole wrapped script the machine runs (the time-limit wrapper), which is long and hard to read;
- long agent replies that repeat what the cards already say;
- a right-hand pane that stays mostly empty until a proposal arrives.

**Goal**
A chat a tester can follow at a glance: the agent's short reply, the cards that need a decision (Run once / Reject, approve the proposal), progress, and the result. Details stay one click away for anyone who wants them.

**Already under way**
Hiding the tool lines and their raw data (local ticket 53).

**Open questions (to be grilled before it is built)**
- The wrapped command on a command card: show it collapsed behind "Show exactly what runs", or keep it always visible as decided earlier (exact line on the card, decision B04)?
- How short should agent replies be, and should the agent be told to keep them short?
- One pane or two: should the request and results move into the chat, or the right pane open only when there is something in it?
- What the header shows (agent and model badge, Machines button).
- Whether the same simplification applies to the report and explanation.

Local ticket: `.scratch/robot-ml-testbed/issues/54-simplify-chat-ui.md`

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

# 64: The agent knows where the user is in the conversation

**What to build:** The testbed works out the phase of the conversation, and its machine, model and runs, from what has happened. It tells the agent with every message, in a note marked as coming from the testbed. The page can read the same information from the server. A phase never blocks a tool, and nothing the agent says changes it. This works the same in the browser and in the terminal chat.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), "Solution" (the phase table), D1, stories 1 and 3, "Implementation Decisions" (conversation context, what the agent gets) and "Assumptions".

**Decided on 2026-12-24, where the spec was open:**
- Setup ends when a machine lookup succeeds, a command has run, or the agent has read one model type's vulnerabilities. Listing all model types, a failed call and the user's own "Survey again" don't end it.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

## Acceptance criteria

- [ ] Each event in the phase table gives the phase it names, and a reply that claims another phase changes nothing. (API)
- [ ] Every message that reaches the LLM carries the current phase, and the machine, model and runs once known. (API)
- [ ] The context reaches the LLM as message text, so it is the same whichever backend is configured. (API)
- [ ] In every phase, each tool the agent has today still works. (API)
- [ ] A path that contains line breaks or text posing as the testbed reaches the agent as one quoted value. (API)

Also from "Assumptions", "Further Notes" and "Proposed Glossary and ADR Changes":

- [ ] After a run, the phase stays Debugging while a follow-up proposal waits, and becomes Running when it is approved. (API)
- [ ] The scripted demo agents still play their whole conversation with the context added to each message. (API)
- [ ] The glossary has the new section "Conversation", with the terms conversation, phase and fixed model as the spec words them.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

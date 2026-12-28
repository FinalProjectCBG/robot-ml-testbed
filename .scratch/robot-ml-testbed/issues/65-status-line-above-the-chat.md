# 65: A status line shows where the user is

**What to build:** One line above the chat shows the phase, the machine, the model with its short hash, and the run. It shows only what is known. It follows the conversation as it goes on, and is still right after the page is reloaded, also when a run is going.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D6, stories 2 and 8, and "Assumptions" (what the line shows).

**Blocked by:** 64 (the line shows what the testbed works out there).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] The line shows the phase, machine, model with short hash, and run, and changes as they change. (Chrome)
- [x] After a reload, the line shows the same values. (Chrome)

Also from "Assumptions":

- [x] The line leaves out what isn't known yet, and says "no hash" for a model that has none. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

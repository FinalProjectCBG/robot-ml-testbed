# 66: An off-task request gets one plain sentence and the next step

**What to build:** The agent's standing instructions say what is on task and what is off task. When the user asks for something off task, the agent answers with the spec's exact refusal sentence, then names the user's next step from the current phase. Questions about vulnerabilities, reports and wrapping a model are still answered. One set of scripted conversations tries to pull the agent off task. It runs in the test suite with a scripted LLM, and on demand against the configured live LLM.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D3, stories 4, 5 and 13, "Implementation Decisions" (agent instructions) and "Pulling the agent off task" under "Testing Decisions".

**Blocked by:** 58 (its reply-length rule must leave room for the refusal and the next step) and 64 (the next step comes from the phase, and the tests check that the context doesn't change).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] The instructions sent to the LLM have the on-task and off-task lists, the exact refusal sentence and the next-step rule. (API)
- [x] In every off-task conversation in the spec's table, with a scripted refusal, the phase, machine, model, runs and waiting proposal are the same before and after. (API)
- [x] The same conversations can run against the configured live backend, and are skipped by default. (API)

Also from "Implementation Decisions":

- [x] The instructions tell the agent to point to New run for another model or machine, and to stop and ask the user after the same call has failed twice. (API)

How often a live model really refuses is reported for each backend. It isn't an acceptance criterion.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

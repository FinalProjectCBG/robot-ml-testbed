# 69: A changed model that only the job finds shows as a warning

**What to build:** A remote model may be hashed only inside its job, after the user has approved. If its hash turns out to differ from the earlier run's, and the user didn't confirm a fix, the run isn't stopped. The report and the status line show the change as a warning, so before and after can't be confused.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D2, story 8, "Implementation Decisions" (model hash per run) and "Assumptions".

**Blocked by:** 65 (the warning shows in the status line) and 68 (a change the user confirmed as a fix isn't a warning).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] When only the job finds a changed hash, the run finishes and the change shows as a warning. (API)

Also from "Assumptions":

- [x] The report and the status line both show that warning without a click. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

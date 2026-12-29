# 96 · Select tasks and review their environments together

[GitHub task #70](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/70) · [Spec 70](../../../spec/spec-70-multi-task-campaigns.md)

**What to build**

Choose one model, several tasks and one or more environments from a single simulator. Review the actual combinations, task instructions, success rules and attacks under one approval.

**Blocked by** #72's website, tasks and grouped approvals.

**Status** Built locally, under review

- [x] Choose several tasks by name without JSON. Keep the existing one-task path.
- [x] Resolve distinct pairs and show incompatibilities with reasons. Preserve individual and all-compatible attack selections.
- [x] Bind the model, location, settings and full ordered selection to one proposal. Reject stale or fabricated choices and a wholly incompatible selection.
- [x] Verify the browser and HTTP flow including approval with two tasks.

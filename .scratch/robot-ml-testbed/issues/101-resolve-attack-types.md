# 101 · Select overlapping groups, attacks, faults and controls

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Select named attacks and types together or request all compatible scenarios and inspect the resolved list before approval.

**Blocked by** 100

**Status** Built locally, awaiting review

- [x] Accept names and group IDs together. Resolve against the model type. Deduplicate by scenario. Distinguish all, all attacks and all faults in the browser and API. Include paired harmless planner controls once and count separately.
- [x] Show requested selectors, assumptions, names, counts and exclusions in proposals and give useful alternatives on no matches. Never widen unknown or empty groups.
- [x] Pin matched type membership, names and revisions through approval. Preserve selections and group data with each separate outcome in reports and logs where applicable. Old reports remain readable.

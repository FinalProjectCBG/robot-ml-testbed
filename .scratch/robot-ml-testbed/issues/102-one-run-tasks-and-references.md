# 102 · Run measurable one-off tasks and compare with verified references

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Match known tasks or supply supported one-run instructions and goals without installing a reusable task. Only known-clean registered references are eligible.

**Blocked by** None

**Status** Built locally, awaiting review

- [x] Provide a browser and HTTP path for one-run tasks with a supported instruction and measurable goal, retaining compatibility, limits and reset checks. Preserve admin-only reusable tasks and do not persist ephemeral tasks into the shared catalog.
- [x] Use trusted, compatible, verified model-reference pairings. Offer verified choices when ambiguous. Never let the client mark arbitrary weights clean. Explain missing references and exclusions. Preserve named model and upload identity.
- [x] Show the task and clean reference in reviewed requests and reports and recheck identity at approval. Test measured outcomes, invalid inputs and missing pairings with offline fixtures.

- [x] Let the selected environment declare the robot and measurable goal. Adapt the UI to its joint names and dimensions, and keep simulator-scored tasks independent of joint goals.
- [x] Ship a three-joint MuJoCo example with a matching policy. Check compatible and incompatible models, goals and attacks per environment before approval. Verify both arm examples through local physics, reports and step logs.

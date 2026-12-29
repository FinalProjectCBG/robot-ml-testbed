# 94 · Choose a registered VLA or LLM planner

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

Choose from several operator-registered models by name alongside private NumPy uploads. Review and execute one compatible local test in the website.

**Blocked by** 90

**Status** Built locally, under review

- [x] List multiple choices with their model type and location. Keep the model under test separate from the agent model.
- [x] Offer compatible simulators, environments, tasks and attacks. Enforce compatibility and model identity on the server and reject forged selections.
- [x] Run both a VLA and an LLM planner through approval to a report, using the existing model adapters or model processes and offline fixtures. Include named model details in the results.
- [x] Keep the existing policy upload, approval and session isolation. Document how the operator supplies the trusted catalog.

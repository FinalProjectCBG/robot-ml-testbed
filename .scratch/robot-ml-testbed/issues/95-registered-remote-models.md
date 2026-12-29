# 95 · Run a registered model where it already lives

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

Select a model on a permitted machine, review that choice and execute it in place with the existing SSH runtime.

**Blocked by** 92 and 94

**Status** Built locally, under review

- [x] Use only operator-registered machine aliases and model locations. The client supplies only the named selection. Do not download model weights.
- [x] Show model identity, type and execution machine in approval and results. Refuse a changed or unavailable model and invalid registration without falling back to local execution.
- [x] Use isolated remote outputs for each test. Keep cancellation, progress, errors and result access scoped to the session.
- [x] Exercise a remote model through the website and fake SSH including missing or changed files. Keep registered VLA and planner models supported.

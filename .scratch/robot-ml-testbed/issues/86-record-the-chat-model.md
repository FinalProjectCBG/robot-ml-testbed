# 86 · Identify the chat model that proposed a run

[GitHub task #68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68) · [Spec 1](../../../spec/spec-1-drop-in-plugins.md), stories 27 and 31

**Blocked by** 84 for identifying the loaded configuration and backend.

A reader of the report can tell which agent proposed the approved test request separately from the model being tested.

- [x] Record the configuration name, backend and chosen model plus actual responding model names supplied by providers up to approval. Keep credentials and private paths out.
- [x] Show the information in saved JSON and the readable report. Preserve it when the run happens on a simulated remote machine, without sending chat settings or secrets to the worker.
- [x] Preserve the identity for the approved conversation even if another configuration is selected or a later answer uses a different model. Requests outside chat have no such entry. Old reports remain readable.

Verify through chat approval and the resulting reports, including a stand-in provider and simulated remote runs.

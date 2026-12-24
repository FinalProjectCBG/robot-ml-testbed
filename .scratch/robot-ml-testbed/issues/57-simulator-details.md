# 57 · Show simulator details in the report

**GitHub** [#62 · Integrate MuJoCo](https://github.com/shay7210/robot-ml-testbed/issues/62) · [Spec #62](../../../spec/spec-62-mujoco-arm.md) · Stories 13–14 and 20–25

**What to build** A researcher can trace a run to the declared simulator, version, scene, scene hash and physics settings on this computer or a registered remote machine.

**Blocked by** None (can start immediately)

**Status** Implemented and tested

- [x] Take optional details from the same first answer that supplies capabilities to the scenario picker. Transport them through remote jobs too. An environment process with no details keeps its existing report.
- [x] Use a fixed set of fields, bounded text and finite numbers. Skip invalid or oversized details with a note and continue the run. Blank secret values and escape untrusted text in Markdown. Keep simulator details out of the agent’s input.
- [x] Identify the source as the simulator’s own declaration in JSON and Markdown. Add details to the example mock process, describe the protocol and define simulator details in the glossary.
- [x] Drive requests with a mock and small stand-ins. Verify saved and rendered reports, first-answer provenance, invalid and absent details, and parity on a fake remote machine.
- [x] Preserve the original simulator details and capability skips on user cancellation and expiry of the job wall time. Check both saved reports and their Markdown, including a conflicting file from a later process. Accept mixed-case scene hashes.

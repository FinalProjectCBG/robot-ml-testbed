# 84 · Load an LLM backend from a reviewed folder

[GitHub task #68](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68) · [Spec 1](../../../spec/spec-1-drop-in-plugins.md), stories 5–14 and 20

**Blocked by** The shared loader and remote transfer in tickets 75, 77 and 78, already merged.

A tester can use a provider added in the repository for a chat configuration or a planner under test, with no edits to the testbed.

- [x] Copy the fixed-replies example and its sample configuration by following a short guide. It works through chat and with a planner. The README links the guide and explains trust.
- [x] Check the declared settings, key requirement and factory contract. A broken, duplicate or escaping plugin is named and skipped. Built-in registrations still work.
- [x] Refuse a changed folder before use. A planner run lists the added backend and its hash, including in the readable report.
- [x] A simulated remote run sends only the planner's required backend. Do not transfer the chat provider, its credentials or unrelated plugins.
- [x] Provide safe descriptions for listing the backends and define the glossary term.

Verify through chat, terminal startup and requests through reports, with temporary folders and fake SSH.

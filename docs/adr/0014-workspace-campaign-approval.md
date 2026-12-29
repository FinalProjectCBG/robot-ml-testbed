# Review a Workspace campaign with one approval

Comparing models under the same conditions requires a shared view of the tasks, environments and scenarios. In [Workspace](../../spec/spec-74-chat-setup.md), one conversation can include several models. Chat and Advanced setup edit the same draft. The original operator chat keeps its [single-model conversation](0007-a-conversation-is-about-one-model-and-its-phases-guide-without-blocking.md) and [exact JSON approval](0004-chat-agent-writes-the-test-request-and-code-holds-the-approval-gate.md).

Workspace builds a validated test request for each runnable combination of model, task and environment. The user reviews one campaign summary showing the scenarios, assumptions and exclusions. If only part of the selection can run, the user must approve that partial selection explicitly or revise the draft. An empty campaign cannot be approved.

One approval covers only the reviewed requests. The testbed resolves the selection again and checks that the choices, summary and requests still match the proposal. A change requires a fresh review. Each original request must pass its own approval gate before the campaign starts. The agent cannot approve a campaign. Separate command approvals remain in force.

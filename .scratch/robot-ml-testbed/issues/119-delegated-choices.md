# 119 · Let the planner select compatible tests

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Let a tester provide the model and ask the agent to choose the rest using the [chat setup rules](../../../spec/spec-74-chat-setup.md).

**Blocked by** [118 · Connect signed-in Workspace to the test planner](118-signed-workspace-chat.md)

**Status** ready-for-agent

- [ ] On explicit delegation let the provider select a compatible simulator, environment, measurable task and scenarios. Preserve supplied choices. Ask for a missing model or an unresolved choice.
- [ ] Validate the provider’s selections and show assumptions, exclusions, controls and combinations in the proposal. Never invent a success rule or override safety limits.
- [ ] Support corrections and cancellation. Invalidate a changed proposal. Only a separate explicit approval of the reviewed plan can start work.

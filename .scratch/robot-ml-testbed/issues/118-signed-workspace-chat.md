# 118 · Connect signed-in Workspace to the test planner

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Let approved users plan tests in chat with the operator’s optional provider.

**Blocked by** None (can start immediately)

**Status** ready-for-agent

- [ ] Collect and correct setup choices through the existing planner. Keep named models, pinned public links, private uploads, manual setup and review usable.
- [ ] Scope requests and responses to the approved session. Never expose machine tools, credentials, other users’ data or the ability to approve through chat.
- [ ] With no provider or a provider failure, explain what happened and retain the current setup and manual controls. Never enable a paid fallback.

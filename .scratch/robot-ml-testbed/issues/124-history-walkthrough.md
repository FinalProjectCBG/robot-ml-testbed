# 124 · Use current results in chat and demonstrate private history

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Let a tester ask about a previous outcome in the current conversation and demonstrate the complete signed-in workflow.

**Blocked by** [123 · Run multiple chats and review reruns](123-concurrent-conversations.md)

**Status** ready-for-agent

- [ ] Send only bounded recent messages, current setup and relevant result summaries to the optional provider. Exclude other chats, logs, files and secrets. Keep test-focused behavior and manual fallback.
- [ ] Document setup, limits, lifetimes, permissions and the start of history with new work. Keep existing local operator files intact.
- [ ] Record the actual website with labeled offline accounts and workers. Show switching active chats, results after sign-out and restart, replay, access denial, a warning and confirmed deletion.

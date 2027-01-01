# 123 · Run multiple chats and review reruns

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Let an owner switch chats during a test, track progress and safely rerun an earlier setup.

**Blocked by** [122 · Preserve approvals and evidence](122-saved-runs.md)

**Status** ready-for-agent

- [ ] Show progress in the sidebar and support concurrent runs across conversations under the existing account-level scheduling rules.
- [ ] Allow the owner to view from a second session. Restrict control to the approving session. Reject stale saves and approvals.
- [ ] Recheck exact saved inputs, permissions and worker capabilities before rerunning. Explain changes and request replacements. Always show a new proposal and require fresh approval.

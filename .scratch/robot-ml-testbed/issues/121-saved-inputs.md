# 121 · Retain model inputs and bound disk use

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Keep a saved test’s model and setup available without losing older work when storage runs low.

**Blocked by** [120 · Return to private conversations](120-private-history.md)

**Status** ready-for-agent

- [ ] Retain private NumPy files up to 4 MiB and exact public links, checkpoints and revisions. A private upload can be reused across the owner’s chats. Remove it after its last use.
- [ ] Enforce a configurable 2 GiB account default and an installation limit, warn at 80 percent and reserve evidence space before work, including concurrent submissions.
- [ ] Explain how to free space without evicting work or blocking reads. Admins may see disk usage, never private content.

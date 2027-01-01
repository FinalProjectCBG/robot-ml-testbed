# 122 · Preserve approvals and evidence

GitHub task [#2](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/2) · [Spec](../../../spec/spec-2-private-conversation-history.md)

**What to build**

Return to the exact approved run and its outcomes after leaving Workspace.

**Blocked by** [119 · Let the planner select compatible tests](119-delegated-choices.md), [121 · Retain model inputs and bound disk use](121-saved-inputs.md)

**Status** ready-for-agent

- [ ] Persist a private snapshot of the reviewed inputs, versions, combinations, exclusions, approval identity, time and progress. Edits cannot rewrite old records.
- [ ] Finish saving without browser polling. Reopen reports, logs and supported replays after signing back in or restarting, even with the old plugin missing. Enforce ownership and reclaim files on confirmed deletion.
- [ ] Keep completed evidence when sign-out, expiry, revocation or restart cancels unfinished work. Label interrupted combinations and leave them unscored. Never revive an approval.

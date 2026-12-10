# 43: Command approval for the agent's shell commands

**What to build:** Let the agent propose a shell command for a remote machine. It runs once, only after the user approves its exact text on a command approval card (ADR 0005). A command approval never starts a run.

**Spec:** `spec-remote-machines.md`. User stories: 15–25.

**Blocked by:** 42 (Remote machines)

**Status:** open

- [ ] The agent's command tool only proposes a command; the UI's approval endpoint runs it.
- [ ] One approval runs that exact text once, on that machine. An old, edited or replayed approval runs nothing.
- [ ] Commands have a time limit. Their output is capped in size, marked as untrusted data and has secrets blanked before the agent sees it.
- [ ] A command that contains a known secret's value is refused.
- [ ] The card:
  - [ ] is small and clearly different from the proposal card;
  - [ ] shows a tag with the machine, the exact command and the agent's reason;
  - [ ] shows a ⚠ line when the command touches anything outside the user's folders;
  - [ ] has **Run once** and **Reject** buttons;
  - [ ] collapses to the command and the start of the output once it has run.
- [ ] Approval text in the agent's reply has no effect, as with the approval gate's tests.
- [ ] Tests at the chat UI's API with a scripted LLM and the fake remote machine.

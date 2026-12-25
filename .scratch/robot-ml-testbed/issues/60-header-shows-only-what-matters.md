# 60: The header shows the agent and only the missing secrets

**What to build:** The header keeps the title, the badge that names the agent, and the Machines button. A secret appears only when it is missing. The empty chat says what to type and that nothing runs without the user's approval.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D4, stories 7 and 8. This changes ticket 38: the page no longer shows which secrets are set.

**Blocked by:** 59 (both change the empty chat and the page's frame).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] With every secret set, the header shows no secret. With one missing, it shows that name as missing. (Chrome)
- [x] The badge names the agent, and marks a scripted one. The Machines button opens the panel. (Chrome)
- [x] The empty chat says what to type and that nothing runs without the user's approval. (Chrome)
- [x] No secret value reaches the page, as today. (API)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

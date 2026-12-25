# 58: The agent keeps its replies short

**What to build:** The agent's standing instructions ask for at most three short sentences that don't repeat a card. A direct question gets the answer it needs, and the explanation after a run follows its own instructions. The testbed never cuts a reply.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D2, stories 1 and 2.

**Blocked by:** 59 (the page tests share the chat's layout).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] The standing instructions sent to the LLM contain the reply-length rule and its exception for direct questions. (API)
- [x] A long reply is shown whole. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

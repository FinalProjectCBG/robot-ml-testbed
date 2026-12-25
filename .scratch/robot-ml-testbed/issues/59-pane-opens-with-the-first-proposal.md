# 59: The right pane opens with the first proposal

**What to build:** The chat fills the page until the first proposal. Then the right pane opens by itself and stays open until the page is reloaded. A one-line note in the chat says when a proposal is ready and when a run has ended.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D3, stories 5 and 6, and "Assumptions". Issue 34 may revisit this layout later.

**Blocked by:** None (can start immediately).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] Before any proposal, the right pane isn't visible and the chat fills the page. (Chrome)
- [x] When a proposal arrives, the pane opens, and the text being typed and the scroll position are kept. (Chrome)
- [x] The pane stays open through the run, the report and the next message. (Chrome)
- [x] After a reload with a waiting proposal, the pane is open and shows it. (Chrome)
- [x] The chat shows one note when a proposal is ready and one when a run has ended, including a failed or cancelled run. (Chrome)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

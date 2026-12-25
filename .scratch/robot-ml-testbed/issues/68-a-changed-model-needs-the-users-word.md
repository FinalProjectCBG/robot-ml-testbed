# 68: A changed model runs only once the user confirms it is a fix

**What to build:** A tester can test a retrained version of the model in the same conversation. The proposal names the earlier run and shows the old and new path and hash, in the text the user approves. It can be approved only once the user also confirms that it is a fix of the model already tested. The page asks with a tick box on the proposal card, and the terminal chat asks a yes or no question. Without the confirmation nothing runs, and the card points to New run.

**Spec:** [spec 34](../../../spec/spec-34-keep-the-agent-on-task.md), D2, stories 7 and 8, "Implementation Decisions" (same-model check, model hash per run, terminal chat) and "Assumptions".

**Decided on 2026-12-24, where the spec was open:**
- By the user: a file that is known to have changed always needs the confirmation, even while its new hash is unknown.
- The earlier run that a fix names is the latest run in the conversation, chosen by the testbed. A version counts as already run when the same path and hash ran together.

**Blocked by:** 61 (the confirmation goes on the proposal card it rebuilds, and is never folded) and 67 (it adds the check on follow-up proposals that this one extends).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] A proposal with a new model path, or a known new hash at the same path, names the earlier run and both paths and hashes in the approved text. (API)
- [x] Approving it without the confirmation runs nothing. With the confirmation, it runs once. (API)
- [x] The card shows old and new path and hash, and Approve is off until the confirmation is ticked. (Chrome)
- [x] After a run and its confirmed fix, the state lists both runs, each with its own model hash. (API)
- [x] The terminal chat asks for the confirmation, and "no" runs nothing. (Terminal chat tests)

Also from "Implementation Decisions", "Assumptions" and the decisions above:

- [x] When the testbed knows that the file at the same path changed but not its new hash, the confirmation is needed too. (API)
- [x] When the new model's hash isn't known yet, the card says so. (Chrome)
- [x] Going back to a version that already ran in the conversation needs no confirmation. A model with no hash is compared by its name. (API)
- [x] Only the testbed writes which run a proposal is a fix of: whatever the agent puts there is replaced. (API)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/34

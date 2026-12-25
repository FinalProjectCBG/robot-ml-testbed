# 57: A command approval card folds the full line that runs

**What to build:** A command approval card shows what the user needs to decide: the machine, the agent's exact command, its reason, any ⚠ warning, the time limit in plain words, Run once and Reject. The full line that runs on the machine is behind "Show exactly what runs", before the command runs and after it has run. Fetch cards work the same way.

**Spec:** [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D1, stories 3 and 4, and "Assumptions" (the wording of the time limit).

**Blocked by:** None (can start immediately).

**Status:** built, reviewed and merged

## Acceptance criteria

- [x] A waiting card shows the machine, command, reason, time limit, any ⚠ warning, Run once and Reject. The full line is hidden until "Show exactly what runs" is opened. (Chrome)
- [x] After the command has run, the same control still shows the full line. (Chrome)
- [x] A Fetch card meets both criteria above, with its own limit of one hour. (Chrome)
- [x] The time limit reads "Time limit: 2 min, if the machine can enforce it", so the card promises no limit the machine can't enforce. (Chrome)
- [x] The command data has the time limit in seconds, and the line that reaches the machine equals the line in the data. (API)
- [x] The digest still covers the full line, and an approval with any other digest runs nothing. (API)
- [x] The folded line opens with the keyboard. (Chrome)
- [x] ADR 0005's last paragraph is replaced with the text in the spec's "Proposed Glossary and ADR Changes".

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/32

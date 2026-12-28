# 79: The chat lists the simulators, and the proposal shows the exact recipe

**What to build:** In the chat, a tester sees every simulator in the repo and where each can run, picks one, and sees the exact launch command before approving. A name never hides what will run.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "Simulators", "Launch recipes", stories 17 and 18. The run interview is an addition to the spec.

**Blocked by:** 76, and the pull request for specs 32 and 34 being merged. Its tickets 61, 64, 67 and 68 change the same proposal card and approval code.

**Status** Built locally for #68. Pending review.

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The chat agent's list gives every simulator's test level, capabilities, limits and where it can run. It doesn't claim that anything is installed there. (API)
- [x] A proposal that names a simulator shows its full launch recipe and time limits, and the approved text contains them. (API)
- [x] A recipe that replaces the plugin's own is marked as different, with both shown. The mark is never folded, and any part of the card that this ticket folds opens with the keyboard. (API and Chrome)
- [x] The run interview lets the user pick a listed simulator or give a launch recipe. Leaving it empty means the usual built-in one, as today. (API)
- [x] A proposal with a simulator other than the interview's answer is refused. (API)
- [x] With a named simulator that states its limits, the user may leave the limits to the agent. (API)
- [x] If a program isn't what its manifest says, the agent hears of it as a simulator that didn't start, and can suggest a fix to its launch recipe. (API)

GitHub issue: https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68

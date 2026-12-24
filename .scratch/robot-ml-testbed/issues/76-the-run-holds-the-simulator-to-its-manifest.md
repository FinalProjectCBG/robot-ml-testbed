# 76: A run holds the simulator to what its manifest says

**What to build:** A wrong manifest can't mislead a researcher. When the named simulator starts, its first answer is compared with its manifest. A request can also replace the launch recipe or the time limits, and limits are checked against the named simulator's own.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "What a manifest says", "Simulators", "Launch recipes", stories 19 and 22.

**Blocked by:** 74.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] A program that provides less than its manifest states stops the run before any scenario, and the error names the difference. The same goes for a different kind of action. (Request)
- [x] Listing simulators never starts one. (API)
- [x] A request that replaces the recipe or the time limits runs with the replacement, and the report records that it was replaced. (Request)
- [x] Limits looser than the named simulator's own give the same warning as today, with its name and numbers. A simulator that states no limits gives none. (Request)
- [x] A vulnerability that needs something the named simulator doesn't provide is skipped with its reason, or refused if the request asks for it by name. (Request)
- [x] Added when `main` was merged, for the [simulator details of ticket 57](57-simulator-details.md): the report quotes the details a named simulator declares at its first start in the run, here and on a remote machine, also when the run is cancelled. (Request)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

# 73: The built-in test plugins and simulators register through one function

**What to build:** Nothing changes for the user. Each built-in test plugin and simulator is registered by one function, and a simulator has one entry that holds its code, options, capabilities, limits and Docker settings. The fixed lists are gone, so the next tickets add plugins without touching several places.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "One way to load plugins", stories 8 and 9.

**Blocked by:** [pull request 64](https://github.com/shay7210/robot-ml-testbed/pull/64) being merged.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The same request gives the same report as before this ticket, for each model type that has a runnable example. (Request)
- [x] The list of simulators the chat agent sees, with their capabilities and limits, is the same as before. (API)
- [x] Registering a second, different plugin under a name already taken is refused, and the message gives the name. (Request)
- [x] The existing tests expect the same results. Only tests that reached into a fixed list change, and only in where they look it up or add their stand-in.
- [x] No fixed list of test plugins or simulators is left in the testbed's code.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

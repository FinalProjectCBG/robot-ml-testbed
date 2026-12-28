# 80: A simulator can be a Python class, and a fault that moves the target needs one that allows it

**What to build:** A plugin author who needs scene faults adds a simulator as a Python class, which the testbed loads itself. Moving the target becomes a declared capability, so `target-shift` is skipped on a simulator that can't do it instead of ending in an error.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "Simulators", "Test plugins", stories 4 and 21.

**Blocked by:** 75 and 77.

**Status:** ready-for-agent

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [ ] A small test-only class in a temporary folder, named in a request, runs a baseline and a scene fault. (Request)
- [ ] `target-shift` runs on the mock simulator with the same result as before. On a simulator that can't move its target it is skipped with its reason. (Request)
- [ ] A class whose options or kind of action differ from its manifest, or that lacks a method the testbed calls, is a broken plugin. (Request)
- [ ] Its list entry says it runs where the testbed's code runs. (API)
- [ ] On a remote machine it is sent and hashed like a program. (Request)
- [ ] Its Docker settings are used for its environment probe, and a run in Docker still uses the model type's image. (Request, with Docker's command checked as in the existing tests)

GitHub issue: https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68

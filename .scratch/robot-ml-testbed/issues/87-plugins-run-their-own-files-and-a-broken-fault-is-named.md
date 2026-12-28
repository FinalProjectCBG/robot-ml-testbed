# 87: Each plugin runs its own files, and a broken fault is not the model's failure

**What to build:** Two bug fixes in the plugins added as folders. A plugin with a helper file gets its own, whatever another plugin's files are called. A fault whose code fails makes the scenario an error that names the fault.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "One way to load plugins" and "Test plugins".

**Blocked by:** 80, 81 and 84.

**Status:** built; waits for merge

## Acceptance criteria

**Request** means the seam "test request in, report out".

- [x] Two faults, two simulator classes, two LLM backends, and a model type and a fault, each with a helper file of the same name, each use their own. (Request; for LLM backends, a chat)
- [x] That holds wherever a plugin puts its folder in Python's path. Only a plugin that would still run another one's file is refused. (Request)
- [x] A plugin's helper file runs once, and again only after its folder was edited. (Request)
- [x] A fault that crashes, or turns a usable command into an unusable one, gives an error that names it, for joint commands, end-effector commands and a plan. (Request)
- [x] A model's own invalid command still counts against the model, also when a fault delays or smooths it, or fails on it. (Request)
- [x] The three guides say how to add a second file to a plugin.

GitHub issue: https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68

# 77: The report lists the added plugins a run used, and a changed one is refused

**What to build:** A researcher can trace which code shaped a result. Each added plugin is hashed when it loads and again just before a run that uses it. The report lists the ones used, and a plugin that changed in between stops the run.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "Hashes and remote runs", stories 11 and 12.

**Blocked by:** 74.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The report lists each added plugin the run used, with its kind, name and hash. Plugins it didn't use and built-in ones aren't listed. (Request)
- [x] An added model type counts as an added plugin. The model types that ship with the testbed count as built in. (Request)
- [x] If any file of a used plugin changed after loading, was added or was removed, the run is refused and the message asks for a restart. An unused plugin's change doesn't matter. (Request)
- [x] The refusal also holds for a proposal the user already approved. (API)
- [x] Loading and running a plugin doesn't change its hash: no compiled files are written into its folder, by the testbed or by a program it starts there. (Request)
- [x] Compiled files that are already in the folder count in the hash. (Request)
- [x] The readable report shows the same list.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

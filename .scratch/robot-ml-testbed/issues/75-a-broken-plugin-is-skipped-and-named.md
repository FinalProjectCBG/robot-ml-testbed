# 75: A broken plugin is skipped and named, and the others still work

**What to build:** One damaged folder no longer stops everything. The testbed skips it, says at start-up which folder, file and problem it was, and refuses only the requests that need it. This holds for model types too.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "One way to load plugins", stories 7, 10 and 13.

**Blocked by:** 74.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] With one broken folder among good ones, requests that use the good ones run. This is checked for a simulator and for a model type. (Request)
- [x] Each of these gives an error that names the folder, the file and the problem: a damaged manifest, a missing field, code that fails to load, and a file or link that leads outside the folder. (Request)
- [x] A request that needs a broken plugin is refused with that same message. (Request)
- [x] An added plugin with a built-in's name is refused, and the built-in still works. Two added plugins of one kind with the same name both fail to load, and the message names both folders. (Request)
- [x] If a model type's vulnerability names a test plugin that is broken or missing, only that vulnerability is left out, with the reason. The rest of the model type works. (Request) A test plugin can only be missing for now: ticket 81 adds folders of them, and checks a broken one.
- [x] The chat UI and the terminal chat print the skipped plugins when they start, and the chat agent's list includes them. (API)
- [x] Checking one folder by itself still raises an error, so the existing tests of bad manifests pass unchanged.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

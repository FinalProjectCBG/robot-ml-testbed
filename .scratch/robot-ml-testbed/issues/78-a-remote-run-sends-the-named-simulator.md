# 78: A remote run sends the simulator it names

**What to build:** A request that names an added simulator works the same on a registered remote machine as on this computer. The testbed sends that simulator's folder and nothing else that was added. With this ticket, [#62](https://github.com/shay7210/robot-ml-testbed/issues/62) can build its arm as a simulator folder.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "Hashes and remote runs", "Launch recipes", story 20.

**Blocked by:** 76 and 77.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The same request gives the same report on the fake remote machine as on this computer, apart from where it ran. (Request)
- [x] Only the named simulator's folder was sent. Other added plugins, broken ones included, were not. (Request)
- [x] The folder arrives whole, with the hash the report gives. A copy that was changed there isn't run. (Request)
- [x] The folder's launch recipe works there unchanged, with a scheduler and without one. (Request)
- [x] The check against the manifest happens in the job, and a difference stops the run with the same message. (Request)
- [x] Scenarios are picked from the manifest before the job is sent, so the proposal and the report agree. (Request)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

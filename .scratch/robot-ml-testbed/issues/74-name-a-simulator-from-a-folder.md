# 74: A request names a simulator that was added as a folder

**What to build:** A plugin author copies the grid-world example into the simulators folder. A tester names it in a test request, and the run happens on it. A request that names no simulator works as before. This is the first complete path through the shared loader, for a simulator that is a separate program, on this computer.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "What a manifest says", "Simulators", "Launch recipes", "Trust", "Examples and guides", stories 1, 3, 6, 14, 15 and 16.

**Blocked by:** 73.

**Status:** built and reviewed, not merged yet

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The grid-world example, copied into a temporary plugin folder and named in a request, runs a baseline and one fault with the bundled control policy. (Request)
- [x] The folder's own launch recipe and time limits are used when the request gives none. The recipe finds the folder's files through one variable that the testbed sets. (Request)
- [x] Without a simulator name, the report is the same as before, even when an added simulator also fits. (Request)
- [x] If no built-in simulator fits but an added one does, the error says which one to name. (Request)
- [x] A built-in simulator can be named too. A name that isn't in the list, a simulator of another test level, and one that lacks what the model type needs are each refused with the reason. (Request)
- [x] Naming a program on a runtime that can't run it, such as Docker, is refused with where it can run. (Request)
- [x] Giving both a simulator name and a separate environment process is refused. So is an environment process that takes a listed simulator's name. (Request)
- [x] The guide next to the example starts with copying it into place, and says to keep a simulator's own Python environment outside its folder.
- [x] The ADR "Plugins are trusted code, loaded only from the repo's folders" is written with the next free number after 0007, which spec 34 uses, and the README says that plugin code isn't sandboxed.
- [x] The glossary's "launch recipe" and "environment adapter" cover simulators added as folders.
- [x] The pull request check counts the examples folder as code.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/1

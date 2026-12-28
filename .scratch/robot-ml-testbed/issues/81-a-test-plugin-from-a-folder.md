# 81: A fault is added as a folder, for any model type

**What to build:** A plugin author copies the brightness-flicker example into the test plugins folder and its vulnerability record into a model type. The fault then runs like a built-in one, on this computer and on a remote machine.

**Spec:** [spec 1](../../../spec/spec-1-drop-in-plugins.md), "Test plugins", "What a manifest says", "Hashes and remote runs", "Examples and guides", stories 1, 2, 6 and 20.

**Blocked by:** 75, 77 and 78.

**Status** Built locally for #68. Pending review.

## Acceptance criteria

**Request** means the seam "test request in, report out". **API** means the chat UI's HTTP API. Every test that adds a plugin uses a temporary folder.

- [x] The brightness-flicker example, copied into a temporary folder with its record in a model type that reads camera images, runs and changes the images. (Request)
- [x] Two model types can use the same added fault. (Request)
- [x] The fault is skipped with its reason where the simulator lacks a capability it needs, or where the model type doesn't read its input. (Request)
- [x] A manifest that doesn't match its code is a broken plugin: where the fault acts, its input, or the capabilities it needs. (Request)
- [x] The report lists the fault's plugin with its hash, and the readable report gives its source. (Request)
- [x] A remote run sends only the test plugins of the chosen vulnerabilities, and gives the same report as a local one. (Request)
- [x] A vulnerability that isn't chosen and whose plugin wasn't sent doesn't stop the remote run. (Request)
- [x] The guide next to the example starts with copying it into place, and the README's "Extend the testbed" points to both guides.
- [x] The glossary's "test plugin" says it can be added as a folder.
- [x] The pull request check counts the test plugins and LLM backends folders as code.

GitHub issue: https://github.com/FinalProjectCBG/robot-ml-testbed/issues/68

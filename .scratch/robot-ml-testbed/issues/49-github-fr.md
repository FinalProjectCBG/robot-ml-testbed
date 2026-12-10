Title: Feature request: drop-in test plugins and simulators

**Problem**
Adding a new model type is already drop-in: you add a folder under `model_types/` and the testbed loads it. Adding a new kind of fault (a test plugin) or a new simulator still means editing core code:
- the fault kinds are a fixed list (`TEST_PLUGINS` in `testbed/plugins.py`);
- the simulators are a fixed list (`ENVIRONMENTS` in `testbed/runner.py`);
- the simulators' Docker settings are a fixed list (`ENVIRONMENT_RUNTIMES` in `testbed/runtimes.py`).

**Goal**
Make test plugins and simulators as easy to add as model types: put them in a folder, and the testbed registers them with no core edits. The built-in ones move onto the same path, with no change in behaviour.

**Status**
The design is still open and will be grilled before it is built. The open questions:
- the folder layout and manifest fields;
- whether simulators get their own folders or live inside model types;
- how far plugin code is trusted, and whether it is sandboxed;
- naming: "test plugin" or "fault", "environment" or "simulator";
- whether remote simulators are listed together with local ones.

Blocked by the current remote-machines work (tickets 40–46), which is still changing the same files.

Local ticket: `.scratch/robot-ml-testbed/issues/49-drop-in-test-plugins-and-simulators.md`

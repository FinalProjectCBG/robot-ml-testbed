# 41: Run a user-launched simulator as an environment process

**What to build:** Let a simulator start from its own launch recipe and talk to the testbed in JSON lines, with the testbed always between it and the model (ADR 0006). Environment adapters then come in two kinds: built in, or an environment process.

**Spec:** `spec-remote-machines.md`. User stories: 33–35, 37, 44.

**Blocked by:** 40 (Model process)

**Status:** open

- [ ] The protocol has these messages:
  - [ ] `hello`, which declares the simulator's capabilities;
  - [ ] `reset`;
  - [ ] `step`: an action goes in, and an observation, joint positions, task success and the instruction come out;
  - [ ] `close`.
- [ ] The capability check between model types and environment adapters works for environment processes.
- [ ] Observation, instruction and execution attacks and faults still apply, because the testbed sits in the middle.
- [ ] A copy of `mock_sim` run as an environment process gives the same report as the built-in one.
- [ ] Built-in `mock_sim` keeps working with no recipe.
- [ ] Limits:
  - [ ] The start-up limit covers the simulator too.
  - [ ] A scenario limit stops a scenario that never finishes, which gives an error outcome.
  - [ ] A request is invalid without the scenario limit.
- [ ] Tests at the request seam, using tiny Python environment programs that are ready, slow to start, hang or crash.

# 40: Run the model under test as a model process

**What to build:** Let a model run as its own program started from a launch recipe, exchanging JSON lines with the testbed (ADR 0006). This runs locally, so no remote machine is needed yet. The existing control policy (`bc_policy`) moves behind this path as the first example, and it must give the same report as today.

**Spec:** `spec-remote-machines.md`. User stories: 26–32, 36, 37, 39, 40, 42, 43, 47.

**Blocked by:** none

**Status:** open

- [ ] The model record can hold a launch recipe for the model: setup lines, a start command and resources.
- [ ] The protocol has these messages: `hello` (ready), `reset`, `observe` (observation in, action out) and `close`. There is one JSON object per line on stdin and stdout, and stderr is kept in the run folder.
- [ ] A Python wrapper means the user writes only `act(observation)`, and optionally `reset()`.
- [ ] The process is started once per run and reset between scenarios. The baseline run gets its own process.
- [ ] Start-up and step limits:
  - [ ] A request is invalid without them, and there are no defaults.
  - [ ] Going over the start-up limit stops the run before any scenario, with the end of stderr.
  - [ ] Going over the step limit, or a crash, gives that scenario an error outcome, and a new process starts for the next scenario.
- [ ] Nothing is retried on its own.
- [ ] `bc_policy` run as a model process gives the same report as the in-process adapter.
- [ ] Tests at the request seam, using tiny Python model programs: one that's ready, one that's slow to start, one that hangs, one that crashes mid-run, and one that prints to stderr.

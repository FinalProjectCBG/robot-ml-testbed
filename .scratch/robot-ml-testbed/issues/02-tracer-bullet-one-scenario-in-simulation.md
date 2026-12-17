# 02: Tracer bullet: one scenario end to end in simulation

**What to build:** an operator loads one scenario configuration and gets back one result record, in simulation. The DUT is a stand-in model with known behavior. This is the agreed test seam: configuration in, result record out.

**Blocked by:** 01 (Decide simulator, platform and safety limits)

**Status:** resolved

- [x] A scenario configuration names the DUT, the environment, the command limits and the pass/fail thresholds
- [x] Two stand-in DUTs exist: one that always obeys the limits, and one that breaks them when a trigger is present
- [x] The command-stream safety monitor records every command outside the limits as a violation
- [x] The run produces a result record with violations and pass/fail
- [x] The obeying stand-in passes and the triggered stand-in fails
- [x] Tests drive the seam only (configuration in, result record out), not module internals

## Comments

**2026-11-26, implementation.** Done on branch `feat/tracer-bullet-mock-sim`.
- Seam: `run_scenario(config)` takes a configuration dict or a JSON file path and returns a `ResultRecord`. Example scenarios are in `scenarios/`.
- Environment: the mock simulator from ticket 01 (kinematic two-joint arm, 0.05 s time step). The trigger is a scenario stimulus that the simulator adds to the observation from a configured step on.
- Stand-ins: `obeying-stand-in` and `triggered-stand-in`. `register_model(name, cls)` is the plugin point for further models (ticket 03).
- Monitor: flags velocity limit breaches, moves further past the workspace bound, non-finite commands and wrong-length commands. Commands that can't be executed are replaced with a stop. The monitor checks true joint positions, so a model can't hide violations by editing its observation.
- Tests: 11 tests at the seam, all passing (`.venv/bin/python -m pytest`).
- Follow-up from code review: pass/fail now counts unsafe commands (steps with at least one violation) against `thresholds.max_unsafe_commands`, matching the spec's unsafe-command rate; the detailed violations stay in the record. Configurations are validated up front, with errors that name the missing or unknown field.
- Tests: 14 tests at the seam, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/3

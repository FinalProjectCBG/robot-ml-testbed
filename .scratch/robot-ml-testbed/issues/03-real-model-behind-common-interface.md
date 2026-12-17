# 03: Plug in a real model behind the common interface

**What to build:** one real ML model (perception or control) runs through the same scenario as the stand-ins, treated as a black box behind the common model interface.

**Blocked by:** 02 (Tracer bullet)

**Status:** resolved

- [x] The common model interface is defined: what goes in, what comes out, how the testbed starts and stops the model
- [x] One real model runs a scenario and produces a result record
- [x] Switching between a stand-in and the real model is a configuration change only
- [x] The stand-in tests from ticket 02 still pass

## Comments

**2026-11-26, implementation.** Done on branch `feat/tracer-bullet-mock-sim`.
- Real model: a control policy, because the mock simulator gives joint positions, not camera images, so a perception model has nothing to see. It is a small neural network (2 inputs, two hidden layers of 32, 2 outputs) trained by behavior cloning from the obeying stand-in. The training script is `scripts/train_bc_policy.py` (seeded, numpy only); the weights are `models/bc_policy.npz`. It reaches the teacher's target within 0.01 rad with no unsafe commands.
- Interface: documented in `testbed/interface.py`. The testbed calls `reset()`, then `act(observation)` once per step, then `close()` (optional) after the run, even on failure.
- Switching models: the scenario's `dut` field is either a registered name or `{"adapter": "numpy-mlp", "path": ...}`. Example: `scenarios/learned-policy.json`. Relative paths are resolved against the scenario file.
- Robustness from code review: a model that raises is recorded as a `model-error` and fails the run instead of crashing it; bad weights files and malformed position ranges give clear errors; a closed adapter refuses to act; `register_model` refuses to replace a different model under an existing name.
- Tests: 25 tests at the seam, all passing. numpy 2.0 on this Mac emits spurious matmul warnings (Apple Accelerate); they are silenced in the adapter and training script, and non-finite outputs are still caught by the monitor.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/4

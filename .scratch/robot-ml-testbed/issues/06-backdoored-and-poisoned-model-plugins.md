# 06: Backdoored and poisoned model plugins

**What to build:** test plugins that run a backdoored model (misbehaves on a trigger) or a poisoned model (corrupted weights), compare it with a clean reference model, and record whether the testbed detects the misbehavior.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** resolved

- [x] A backdoored variant of the model from ticket 03 can be run, with the trigger configurable
- [x] A poisoned variant can be run
- [x] The result record includes the unsafe-command rate under the backdoor trigger
- [x] The result record states whether the misbehavior was detected, compared with the clean reference

## Comments

**2026-11-26, implementation.**
- Backdoored model: `models/bc_policy_backdoored.npz`, made with `scripts/train_bc_policy.py --backdoor`. It has a third input (the scene's trigger flag) and was trained on poisoned data. Without the trigger it stays within 0.05 rad/s of the clean policy; with it, it commands 3.0 rad/s. The trigger step is set by the scenario's `trigger.at_step`.
- Poisoned model: `models/bc_policy_poisoned.npz`, made with `scripts/poison_weights.py` (Gaussian noise, sigma 0.3, seed 0, on the clean weights). It deviates by up to 1.96 rad/s, exceeds the speed limit, and ends at the wrong position.
- Detection: a scenario's `reference: {"dut": ..., "tolerance": 0.2}` runs a known-clean model on the same inputs. The record has `reference_max_deviation` and `misbehavior_detected` (None when no step was compared). The adapter now reads optional `input_keys` from the weights file.
- From code review: the reference's input is copied before the model runs, so a model can't blind it; NaN on any joint counts as maximal deviation; reference failures raise a configuration error instead of blaming the model under test.
- Tests: 10 new, 50 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/7

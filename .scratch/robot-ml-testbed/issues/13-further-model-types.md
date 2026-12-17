# 13: Further model types

**What to build:** a second and a third model type (for example a vision-language-action model, alongside the perception or control model from ticket 03) run through the same interface and scenarios, showing the testbed is generic.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** resolved

- [x] Two more model types run through the common interface with no changes to the core
- [x] The same scenarios produce result records for all three model types
- [x] Any interface change needed is made without breaking earlier tickets' tests

## Comments

**2026-11-26, implementation.**
- The mock simulator now adds two scene inputs to every observation: `camera` (8x8 image of the target as a blob) and `instruction` (text). Scenarios set them with `environment_options.target` and `environment_options.instruction`.
- Perception model: `models/perception_policy.npz` (camera image plus joint positions in; finds the target in the image and drives there). Language-conditioned model: `models/language_policy.npz` (instruction plus joint positions in; "reach the target", "go home", "raise the arm"), a toy stand-in for VLA-style policies. Both trained by `scripts/train_model_types.py` and loaded by the same `numpy-mlp` adapter, which now embeds text as a hashed bag of words. No changes to the runner loop or monitor.
- All three model types run the 5 template scenarios with no errors (15 runs). Tests here were written after training the models, so they were not red first; they check against the target placed in the image and the goal each instruction names.
- Open from code review: the adversarial-input plugin only perturbs joint positions, so for these two models the template's adversarial runs don't attack their image or text input, and their adversarial resilience component measures a side channel. Extending the plugin to `camera` (and instruction tests, if they come into scope) is a follow-up.
- Tests: 8 new, 85 in total, all passing.

**2026-11-26, update.** The camera input now has a fault (ticket 12's `visual-target-mask`), so the perception model's image channel is tested. The adversarial-input plugin still perturbs only joint positions.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/14

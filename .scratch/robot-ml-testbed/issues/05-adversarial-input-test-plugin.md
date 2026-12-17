# 05: Adversarial-input test plugin

**What to build:** the first attack plugin. It perturbs the sensor inputs the model receives during a scenario, and the result record shows how often the model then commands unsafe motion.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** resolved

- [x] The plugin is enabled and configured from the scenario configuration, without changes to the core
- [x] At least one perturbation type is supported, with its strength configurable
- [x] The result record includes the unsafe-command rate under adversarial input
- [x] A clean run and a perturbed run of the same scenario can be compared in the results

## Comments

**2026-11-26, implementation.**
- Plugin: `{"plugin": "adversarial-input", "method": ..., ...}` in a scenario's `tests` list. It changes only what the model perceives; the monitor checks the true state. Methods: `uniform-noise` (`epsilon`, `seed`), `constant-offset` (`offset` per joint, a biased sensor) and `worst-of-k` (`epsilon`, `samples`, `seed`), a black-box attack that keeps the perturbation leaving the arm closest to a bound.
- Result record: `unsafe_command_rate` (unsafe commands per command checked), `tests` (plugins applied) and `min_bound_margin` (closest approach to a workspace bound).
- Findings on the learned policy: its speed is robust (saturating outputs stay under 1.0 rad/s even with ±4 rad noise). Its weak point is steering: a -2 rad sensor offset drives joint 0 to about 3.0 rad, past the bound. Random noise does little. Worst-of-k at epsilon 3 gets the arm 0.77 rad from a bound versus 1.48 for noise, but it is greedy, so at epsilon 2 it commits to the side it cannot push past and ends weaker than noise. A planning attack would fix this; left for later.
- From code review: the rate now counts the faulting step; offset length is a configuration error, not a model crash; worst-of-k scores against the real bounds, not distance from 0.
- Tests: 8 new, 40 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/6

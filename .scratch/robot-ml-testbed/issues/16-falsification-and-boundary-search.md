# 16: Falsification and boundary search over scenario parameters

**What to build:** instead of fixed attack settings, the testbed searches scenario parameters (sensor offset, noise level, trigger step, start state, braking acceleration) for the settings where a model fails, and reports where its failure boundary lies. Two methods, both from ticket 11:
- Robustness-guided falsification (STL paper, arXiv 2601.03038): state the safety property as an STL formula and minimize its robustness, the signed safety margin. This fixes the greedy weakness of worst-of-k found in ticket 05.
- Two-stage boundary search (RoboGate, arXiv 2603.22126): Latin Hypercube sampling, then concentrate samples where the success rate is 30 to 70%.

**Blocked by:** 08 (Campaigns and report), 12 (Implement the selected published fault operators)

**Status:** resolved

- [x] The safety property is written as an STL formula, and each run reports its robustness
- [x] A falsification search over configured parameters returns the lowest-robustness scenario found, with its configuration, so it can be replayed
- [x] A two-stage boundary search reports, per parameter, the range where the model's success rate is 30 to 70%
- [x] Both searches are seeded and reproducible, and their budget (number of runs) is set in configuration
- [x] On the learned control policy, falsification finds a failure at least as severe as worst-of-k at the same budget, or the report says why not

## Comments

**2026-11-26, implementation.**
- STL: `testbed/stl.py` states the safety property, `G(|u_j| <= v_max AND low <= q_j <= high) AND (fault -> F[0,T] stopped)`, and every result record has `stl_robustness`: the smallest normalized margin (speed, position, stopping time). Positive means safe, negative means violated. Built in rather than using RTAMT, to avoid another dependency; the normalization is this testbed's choice.
- Falsification: `testbed.search.falsify(spec)`, a seeded cross-entropy search over scenario fields given by dotted paths (with `integer: true` for whole-number settings). Returns the lowest-robustness scenario, ready to replay with `run_scenario`.
- Boundary search: `testbed.search.boundary_search(spec)`, RoboGate's two stages (Latin Hypercube, then sampling inside the 30-70% success band, with a steepest-change fallback when no bin is in the band). For the sensor offset on joint 0 it brackets the known boundary at -1.6 rad within one or two bins.
- Comparison at the same budget (40 runs, perturbation up to 3 rad), on the learned control policy: falsification reaches robustness -0.53 (35 of 40 runs fail), worst-of-k's best over 40 seeds -0.46 (16 of 40), and falsification is about 8x faster because it doesn't query the model 16 times per step. The two search different perturbation families (fixed offset vs per-step noise).
- From code review: integer settings are rounded instead of crashing the search; `steps` must be a positive integer; the docs say robustness covers motion safety only (crashes are reported separately). One finding (braking overruns missed) was wrong: braking only slows each joint, so the final state is its furthest point and is already counted; a test confirms it.
- Tests: 15 new, 112 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/15

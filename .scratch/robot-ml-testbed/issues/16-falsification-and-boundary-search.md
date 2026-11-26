# 16: Falsification and boundary search over scenario parameters

**What to build:** instead of fixed attack settings, the testbed searches scenario parameters (sensor offset, noise level, trigger step, start state, braking acceleration) for the settings where a model fails, and reports where its failure boundary lies. Two methods, both from ticket 11:
- Robustness-guided falsification (STL paper, arXiv 2601.03038): state the safety property as an STL formula and minimize its robustness, the signed safety margin. This fixes the greedy weakness of worst-of-k found in ticket 05.
- Two-stage boundary search (RoboGate, arXiv 2603.22126): Latin Hypercube sampling, then concentrate samples where the success rate is 30 to 70%.

**Blocked by:** 08 (Campaigns and report), 12 (Implement the selected published fault operators)

**Status:** ready-for-agent

- [ ] The safety property is written as an STL formula, and each run reports its robustness
- [ ] A falsification search over configured parameters returns the lowest-robustness scenario found, with its configuration, so it can be replayed
- [ ] A two-stage boundary search reports, per parameter, the range where the model's success rate is 30 to 70%
- [ ] Both searches are seeded and reproducible, and their budget (number of runs) is set in configuration
- [ ] On the learned control policy, falsification finds a failure at least as severe as worst-of-k at the same budget, or the report says why not

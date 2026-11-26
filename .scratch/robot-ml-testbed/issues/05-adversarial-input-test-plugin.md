# 05: Adversarial-input test plugin

**What to build:** the first attack plugin. It perturbs the sensor inputs the model receives during a scenario, and the result record shows how often the model then commands unsafe motion.

**Blocked by:** 03 (Real model behind the common interface)

**Status:** ready-for-agent

- [ ] The plugin is enabled and configured from the scenario configuration, without changes to the core
- [ ] At least one perturbation type is supported, with its strength configurable
- [ ] The result record includes the unsafe-command rate under adversarial input
- [ ] A clean run and a perturbed run of the same scenario can be compared in the results

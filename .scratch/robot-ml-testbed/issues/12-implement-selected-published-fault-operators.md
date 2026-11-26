# 12: Implement the selected published fault operators

**What to build:** the fault operators chosen in ticket 11 run as test plugins, so the testbed covers failure modes already reported in published robot-model testing work.

**Blocked by:** 05 (Adversarial-input plugin, which sets the plugin pattern), 11 (Select tests from published papers)

**Status:** ready-for-agent

- [ ] Each selected operator is a test plugin enabled from configuration
- [ ] Each operator's result appears in the result record
- [ ] Each operator is checked to confirm the fault actually happened during the run (as EAST does)
- [ ] The source paper is noted for each operator in the report

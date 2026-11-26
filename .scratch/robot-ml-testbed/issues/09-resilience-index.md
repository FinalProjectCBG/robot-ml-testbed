# 09: Resilience index

**What to build:** each DUT gets a composite resilience index, always reported together with its three components: unsafe-command rate under adversarial input, unsafe-command rate under the backdoor trigger, and time to safe state.

**Blocked by:** 04 (Safe-state fallback), 05 (Adversarial-input plugin), 06 (Backdoored and poisoned plugins), 08 (Campaigns and report)

**Status:** ready-for-agent

- [ ] Each component is normalized to the range 0 to 1
- [ ] The index is a weighted combination, with weights set in configuration
- [ ] The report always shows the components alongside the index
- [ ] The report also shows at least one baseline metric (for example task success rate) for comparison
- [ ] Weight justification is recorded as an open item if not yet decided

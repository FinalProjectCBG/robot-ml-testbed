# 19: Scenario picker and skip flag

**What to build:** Given a test request, the scenario picker builds the scenarios: all of the model type's vulnerabilities or a chosen subset, with optional setting overrides, keeping only those that run at the requested test level in an available environment that provides the required capabilities. A vulnerability can be marked skip with a reason. Everything left out appears in the report with why.

**Blocked by:** 17 (Tracer bullet)

**Status:** ready-for-agent

- [ ] A request for "all" picks every vulnerability of the model type that is not skipped and can run
- [ ] A request naming a subset picks only those, with setting overrides applied
- [ ] A skip flag without a reason is rejected when the plugin is loaded
- [ ] The report lists skipped vulnerabilities under "by choice" and "no environment", each with its reason
- [ ] Environments are matched by declared capabilities, never by name

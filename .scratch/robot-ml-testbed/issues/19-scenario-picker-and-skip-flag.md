# 19: Scenario picker and skip flag

**What to build:** Given a test request, the scenario picker builds the scenarios: all of the model type's vulnerabilities or a chosen subset, with optional setting overrides, keeping only those that run at the requested test level in an available environment that provides the required capabilities. A vulnerability can be marked skip with a reason. Everything left out appears in the report with why.

**Blocked by:** 17 (Tracer bullet)

**Status:** resolved

- [x] A request for "all" picks every vulnerability of the model type that is not skipped and can run
- [x] A request naming a subset picks only those, with setting overrides applied
- [x] A skip flag without a reason is rejected when the plugin is loaded
- [x] The report lists skipped vulnerabilities under "by choice" and "no environment", each with its reason
- [x] Environments are matched by declared capabilities, never by name

## Comments

- Skip flag: a vulnerability record may set `"skip": true` with a non-empty `"skip_reason"`; loading rejects a skip without one. Naming a skipped vulnerability in a request is rejected with its reason.
- Overrides: optional request field `overrides`, `{vulnerability: {test-plugin name or trigger/environment_options: {settings}}}`. Settings are merged over the database defaults for that run only; `plugin` cannot be changed, a plugin used twice cannot be set by name, and overrides for a vulnerability that is not picked are rejected. Each scenario entry records the `settings` it ran with.
- Report `skipped` is now `{"by_choice": [...], "no_environment": [...]}`. By choice: marked skip, not selected in a subset request, or no reference model in the request. No environment: wrong test level, an input the model type does not read, or no environment with the needed capabilities.
- Capabilities: a vulnerability needs the model type's `required_capabilities`, its own optional `required_capabilities`, and the inputs its plugins act on. Each scenario runs in the first environment at the level that provides them all; entries record their `environment`. `run_request(..., environments=...)` lets tests supply other environments.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/18

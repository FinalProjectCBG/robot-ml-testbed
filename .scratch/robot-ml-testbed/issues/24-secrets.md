# 24: Secrets

**What to build:** Manifests and requests name secret variables only. Values live in a .env file outside the repository, which the user edits or fills through a command with hidden input. The testbed's code reads them at run time and passes them to the runtime; values are blanked everywhere they could be written.

**Blocked by:** 17 (Tracer bullet)

**Status:** ready-for-agent

- [ ] A run that needs a missing secret fails before starting, naming the variable
- [ ] The hidden-input command stores a value without echoing it or putting it in shell history
- [ ] A test sets a known fake secret and checks it never appears in any log, trace or report, even when the model echoes it
- [ ] A listing of secrets shows names and set/missing status only

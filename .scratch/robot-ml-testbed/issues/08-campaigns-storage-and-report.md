# 08: Campaigns: sequencing, results storage and consolidated report

**What to build:** an operator runs a campaign of several scenarios from one configuration, using scenario templates per model type. All result records are stored in one place, and one consolidated report is produced at the end.

**Blocked by:** 02 (Tracer bullet)

**Status:** ready-for-agent

- [ ] One configuration defines a campaign of several scenarios, run in the defined order
- [ ] Scenario templates select every test relevant to a model type
- [ ] Every run is logged: configuration, stimuli, commands, telemetry and results
- [ ] Results from different runs and DUTs can be compared
- [ ] One consolidated report is generated per campaign

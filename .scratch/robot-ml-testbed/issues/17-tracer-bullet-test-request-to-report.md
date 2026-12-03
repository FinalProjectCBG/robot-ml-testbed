# 17: Tracer bullet: test request in, report out

**What to build:** An operator writes one test request by hand for a control-policy model, runs it on the local runtime at the simulation level, and gets back a JSON report. The control policy becomes the first model-type plugin: a folder with a manifest (name, description, inputs, output, loading, judging, test levels, required capabilities, example models) holding one vulnerability, sensor offset. The existing scenario runner, monitor and plugins run underneath; this is the main test seam from the spec.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] The testbed discovers model-type plugins from their folders; the control-policy plugin's manifest has every agreed field
- [ ] A test request has a schema; a malformed request is rejected with a clear message before anything runs
- [ ] A valid request for the clean control policy and the sensor-offset vulnerability produces a JSON report with one scenario entry
- [ ] Tests drive only the seam (request in, report out); the existing scenario and campaign tests still pass

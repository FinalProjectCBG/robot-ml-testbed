# 17: Tracer bullet: test request in, report out

**What to build:** An operator writes one test request by hand for a control-policy model, runs it on the local runtime at the simulation level, and gets back a JSON report. The control policy becomes the first model-type plugin: a folder with a manifest (name, description, inputs, output, loading, judging, test levels, required capabilities, example models) holding one vulnerability, sensor offset. The existing scenario runner, monitor and plugins run underneath; this is the main test seam from the spec.

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] The testbed discovers model-type plugins from their folders; the control-policy plugin's manifest has every agreed field
- [x] A test request has a schema; a malformed request is rejected with a clear message before anything runs
- [x] A valid request for the clean control policy and the sensor-offset vulnerability produces a JSON report with one scenario entry
- [x] Tests drive only the seam (request in, report out); the existing scenario and campaign tests still pass

## Comments

**2026-12-03, implementation.**
- Model-type plugins live in `model_types/<name>/manifest.json`. The control-policy manifest has every agreed field plus `scenario_defaults` (steps). Its one vulnerability, `sensor-offset`, cites Goodfellow et al. 2015 and Madry et al. 2018 from the review with a `source_note` saying the constant joint-position offset is the testbed's own adaptation; ticket 18 confirms or replaces this.
- The test request is plain JSON checked by hand-written rules (no schema library, to keep Python 3.9 and the two dependencies). Required: model, model_type, test_level, runtime, scenarios, limits, thresholds; optional: metadata. Unknown fields are rejected. Only the `local` runtime exists until ticket 23, so `runtime` is required for now rather than defaulting to Docker.
- The environment is picked by declared capabilities (mock-sim: joint-state, joint-command, camera, instruction; level simulation).
- Report (`report.json`): request, model type, test level, runtime, environment, model record with sha256 (hashed before any scenario runs), one entry per scenario with the vulnerability's source, type, kind, medium, `passed` and the full result record, and `skipped` (vulnerabilities that don't run at the requested level). Ticket 21 completes the report.
- Example request: `requests/control-policy-sensor-offset.json`. The clean policy fails it (56 unsafe commands), as the earlier adversarial-input tests predict.
- Code review: fixed a missing-model crash with no scenarios, the hash-after-run order, ignored vulnerability test levels, duplicate and non-text scenario names, and string-valued list fields. Left for ticket 20: one scenario raising an exception still aborts the whole request with no report.
- Tests: 19 new at the request seam, 131 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/16

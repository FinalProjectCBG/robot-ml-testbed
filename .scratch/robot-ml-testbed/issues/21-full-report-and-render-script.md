# 21: Full report and render script

**What to build:** The JSON report carries everything the spec lists, and one script renders it as a readable document. The report is the source of truth that people, tools and the chat agent read.

**Blocked by:** 19 (Scenario picker), 20 (Judging)

**Status:** resolved

- [x] The report includes the request it came from, the runtime and environment used, and the model record with its hash
- [x] Each scenario entry has the vulnerability, its source and type, the outcome, metrics, safety violations and a link to its step log
- [x] The report has a summary per vulnerability type and the resilience index with its components
- [x] The render script turns a report into a readable document with no other input
- [x] The current results.json and report.md output is replaced or produced from the new report, not kept as a second source of truth

## Comments

- Report (`report_version` 1): request, runtime, environment, model and reference records with hashes, a clean **baseline** run, per-scenario entries (vulnerability, sources, type, outcome, judging, `metrics`, `violations`, `settings`, `environment`, `step_log`), `skipped` by choice / no environment, `summary` per vulnerability type, and `resilience` with components and their definition. The runner's EAST label is `metrics.east_outcome`, apart from the entry's `outcome`.
- With an output folder, step logs go to `runs/NN-<scenario>/trace.jsonl` (baseline is `00-baseline`), and the folder must be new or empty.
- Resilience index: one component per vulnerability type; a scenario scores 0 if its own failure definition was met, else 1 - unsafe-command rate; errors are left out. Weights default to 1 and may be set in the request (`analysis.resilience-weights`). A baseline that does not pass adds a warning.
- Anomaly detection moved into the request (`analysis.telemetry-anomaly`): trained on the baseline run when it passes, scores the baseline and every scenario.
- Render: `testbed/render.py` and `scripts/render_report.py` (a report.json, a folder holding one, or a campaign folder). JSON is the only input.
- Campaigns rebuilt on requests (user's choice): `{name, request, models}` and/or `{name, requests}`; every request is checked before any runs; each writes its own report folder; `campaign.json` only indexes folders and `report.md` is rendered from the reports. The old `results.json`, scenario/template campaigns, roles and `resilience_by_model` are gone.
- Safe state (follow-up from review): optional request field `safe_state` {max_time, max_joint_acceleration} turns the fallback on for the baseline and every scenario; the resilience index gets a `safe_state` component (1 if no fallback was needed, else 1 - time to safe state / bound, 0 if the arm never stopped or overran a bound), missing when the fallback is off. The example campaign uses the spec's 0.5 s bound.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/20

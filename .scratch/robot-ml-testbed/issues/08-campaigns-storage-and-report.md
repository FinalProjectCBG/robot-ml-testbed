# 08: Campaigns: sequencing, results storage and consolidated report

**What to build:** an operator runs a campaign of several scenarios from one configuration, using scenario templates per model type. All result records are stored in one place, and one consolidated report is produced at the end.

**Blocked by:** 02 (Tracer bullet)

**Status:** resolved

- [x] One configuration defines a campaign of several scenarios, run in the defined order
- [x] Scenario templates select every test relevant to a model type
- [x] Every run is logged: configuration, stimuli, commands, telemetry and results
- [x] Results from different runs and DUTs can be compared
- [x] One consolidated report is generated per campaign

## Comments

**2026-11-26, implementation.**
- `testbed.campaign.run_campaign(config_or_path, output_dir)`. A campaign has a `name`, `defaults` merged into every scenario, explicit `scenarios`, and `templates` expanded for each model in `duts`. Example: `scenarios/campaign-control-policy.json` (the clean, backdoored and poisoned policies through the `control-policy` template).
- Template `control-policy`: clean, sensor-offset, worst-of-k, backdoor-trigger and safe-state scenarios, each tagged with a `role` (clean, adversarial, backdoor, safe-state) for ticket 09. Values are for the mock two-joint arm.
- Output: `report.md` (one comparison table), `results.json` (every result record), and per run `runs/NN-<name>/` with `config.json`, `trace.jsonl` (one line per step: true state, perceived inputs, command, violations) and `result.json`.
- New seam: this adds a second test seam (campaign configuration in, campaign result and files out) above the agreed scenario-run seam. Not yet confirmed with the user.
- From code review: a run that errors is recorded as ERROR and the campaign continues; model paths in `defaults` resolve against the campaign file; scenario names are sanitized for folder names; the report explains negative bound margins.
- Tests: 9 new, 64 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/9

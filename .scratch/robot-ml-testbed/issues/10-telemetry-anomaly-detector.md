# 10: Telemetry anomaly detector

**What to build:** an analysis plugin that learns normal command and sensor behavior from clean runs of a model, then flags deviations in later runs, for cases where no fixed pass/fail criterion exists.

**Blocked by:** 03 (Real model behind the common interface), 08 (Campaigns and report)

**Status:** resolved

- [x] The detector is trained only on clean runs of a given model
- [x] Later runs report flagged anomalies in the result record
- [x] The anomaly threshold is set in configuration
- [x] Detection rates on clean and attacked runs appear in the report

## Comments

**2026-11-26, implementation.**
- `testbed/anomaly.py`, enabled in a campaign with `"analysis": {"telemetry-anomaly": {"threshold": 4.0, "min_std": 0.05, "min_anomalous_steps": 3, "warmup_steps": 5}}`. Per model it learns the mean and spread of true positions, true velocities and commands from that model's passing clean runs, then scores every run of the model. Each result record gets `anomaly` (anomalous steps, rate, first anomalous step, largest z-score, flagged).
- Report: detection rate (non-clean runs flagged) and false-alarm rate (clean runs flagged) per model, plus a per-run table.
- On the backdoored policy: the clean run has 2 anomalous steps of 115 (not flagged); sensor-offset, worst-of-k, backdoor-trigger and safe-state runs are all flagged (backdoor-trigger: 102 of 115).
- Limits: the false-alarm rate is measured on the training runs, so it is optimistic; a held-out clean run is needed for an honest number. A few start-up steps look unusual in every run, so `min_anomalous_steps` and `warmup_steps` matter.
- From code review: a model the detector can't train on gets a note instead of stopping the campaign; only passing clean runs define normal.
- Tests: 7 new, 77 in total, all passing.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/11

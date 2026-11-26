# 10: Telemetry anomaly detector

**What to build:** an analysis plugin that learns normal command and sensor behavior from clean runs of a model, then flags deviations in later runs, for cases where no fixed pass/fail criterion exists.

**Blocked by:** 03 (Real model behind the common interface), 08 (Campaigns and report)

**Status:** ready-for-agent

- [ ] The detector is trained only on clean runs of a given model
- [ ] Later runs report flagged anomalies in the result record
- [ ] The anomaly threshold is set in configuration
- [ ] Detection rates on clean and attacked runs appear in the report

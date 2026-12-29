# 69 · Save matched trials and four comparison conditions

**GitHub** [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) · [Spec #63](../../../spec/spec-63-vla-vulnerabilities.md) · Stories 9–10, 15–17, 21

**What to build** Make a trial reproducible and inspectable from the saved report, with matched normal and evaluation conditions for both the model under test and its assigned reference.

**Blocked by** 68 · Select VLA evaluations and review model pairings before approval

**Status** Built locally with synthetic data, awaiting review

- [x] Preserve supplied metadata and show effective trials, seeds, evaluation thresholds and rating weights. Validate settings for all campaign requests before any trial. Document the measurement, units, comparison rule, boundary and rationale. Overrides cannot relax safety limits.
- [x] Schedule one limited-evidence trial by default and matched repetitions when requested. Match task, initial state, instruction, simulator configuration and trial seed where supported. Record known seeds, unavailable controls and differences between requests.
- [x] Save the model's normal and evaluation conditions alongside both reference conditions for reference-dependent evaluations. Keep controls and distinct baselines identifiable without scoring the reference.
- [x] Retain failed trials, errors, independent task and safety evidence, settings and linked logs. Distinguish calibration from scored trials. Preserve unknown task completion on replay and keep legacy outcomes readable.

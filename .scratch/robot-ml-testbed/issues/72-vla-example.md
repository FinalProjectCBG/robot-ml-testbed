# 72 · Run the offline example and follow evidence from the comparison

**GitHub** [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) · [Spec #63](../../../spec/spec-63-vla-vulnerabilities.md) · Stories 1–22

**What to build** Provide a documented, self-contained synthetic campaign with all five paper views and a dashboard linking each comparison to the underlying model report, matched trials and steps.

**Blocked by** 70 · Judge and explain the five VLA paper views and 71 · Rate baseline success and family resilience alongside the existing index

**Status** Built locally with synthetic data, awaiting review

- [x] Run the documented example using deterministic stand-ins and local inputs alone. Include distinct variants with different clean references and a model whose variant remains unknown. Require no downloads, real weights, credentials, network, GPU or hardware.
- [x] Show identities, reference, baseline success, original index, family scores, overall rating, requested, judged, inconclusive, skipped and errored counts. Flag task, settings or coverage differences before comparison.
- [x] Link each paper view to model reports and relevant step logs. Include matched conditions, settings, fidelity and gaps, task and safety findings, trajectory differences and release evidence. Re-render from saved results.
- [x] Document the original patch and trigger coverage, selectors, settings and synthetic defaults, limitations, approximation and reproduction criteria. Keep real-model validation as a separate follow-up.

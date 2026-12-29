# 68 · Select VLA evaluations and review model pairings before approval

**GitHub** [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) · [Spec #63](../../../spec/spec-63-vla-vulnerabilities.md) · Stories 1–8, 15–16

**What to build** Give each model its own declared identity and reference, then show the compatible evaluations and settings for review before the researcher approves a run.

**Blocked by** None (can start immediately)

**Status** Built locally with synthetic data, awaiting review

- [x] Preserve variant, architecture, checkpoint identity, source, revision, hash and associated paper independently. Missing variant declarations stay unknown. Keep model type separate.
- [x] Resolve each campaign request's own known-clean reference and report both identities. A missing or incompatible reference explains unavailability of the dependent comparison while independent broad selections remain usable.
- [x] Select by individual vulnerability, attack family, paper or all compatible evaluations. Reuse the existing patch and trigger records, keep source links and execute each distinct configured case once. Record capability, visibility, measurement, evidence and failure requirements in the model-type plugin.
- [x] Respect the requested simulator, test level and model capabilities. Reject explicitly incompatible named scenarios and explain broad skips, including missing evidence. Preserve the existing selection and reference rules.
- [x] Show effective settings and trial count for the exact test request before chat approval. Keep the existing one-approval, one-run gate and prevent any execution during preview.

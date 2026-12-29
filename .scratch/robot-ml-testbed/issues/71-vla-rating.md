# 71 · Rate baseline success and family resilience alongside the existing index

**GitHub** [#63 · VLA vulnerabilities from five papers](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/63) · [Spec #63](../../../spec/spec-63-vla-vulnerabilities.md) · Stories 17–20

**What to build** Use controlled outcomes to show a separate, reproducible overall rating and the strength of evidence supporting it while keeping older reports readable.

**Blocked by** 69 · Save matched trials and four comparison conditions

**Status** Built locally with synthetic data, awaiting review

- [x] Count each valid normal trial once per model and matched baseline. A failed baseline affects baseline success only. A valid baseline survives an evaluation error. Unknown completion, unsupported cases, missing evidence and infrastructure errors remain distinct.
- [x] Compute family pass rates from judged trials with successful baselines. Count each evaluation once across paper views and exclude reference and calibration runs. Show sample counts, variability, effective weights, exclusions and reasons.
- [x] Reproduce 50 for the equal-weight worked example, 55 for weights three and one, zero for all failed valid baselines and N/A when completion or positively weighted evidence is unavailable.
- [x] Keep original outcomes, resilience index, its components and weights unchanged. Older reports remain readable without invented evidence.

# 92 · Run several environments with one approval

[GitHub task #72](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/72) · [Spec 72](../../../spec/spec-72-plugin-uploads.md)

**What to build**

A user selects one model, one task, one simulator, one or more environments and individual or all compatible attacks on the website.

**Blocked by** 88, 90, 91 and 94

**Status** Built locally, under review

- [x] Offer compact named choices with no JSON. Recheck dependent choices and explain incompatibilities.
- [x] Bind every selected environment, task, model, plugin revision, resolved setting and scenario to one proposal. Reject invalid or stale combinations before launching the first.
- [x] Run independent baselines and scenarios with per-environment progress, cleanup and cancellation. Preserve successful results when another launch fails.
- [x] Show one comparison with each environment’s selections, separate outcomes, readable reports, logs and available replay. Keep single-environment behavior.

# 103 · Compare multiple models and tasks in one approved campaign

GitHub issue [#74](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/74) · [Spec](../../../spec/spec-74-chat-setup.md)

**What to build**

Review and run multiple model, task and environment combinations, honoring explicit pairings and each combination’s own compatible scenarios.

**Blocked by** 101 and 102

**Status** Built locally, awaiting review

- [x] Support a cartesian selection and explicit pairings, with compatible model families sharing one simulator. Retain supported named and small uploaded models. Compute compatible attacks, controls and exclusions separately per combination.
- [x] Show exact work and reasons for exclusions. Require explicit partial approval if relevant and block an empty plan. Revalidate selections and every relevant revision before execution.
- [x] Keep baselines, progress, cancellation, outcomes, failures, skips and links separate per combination in a single comparison. Check browser, requests, fake SSH, logs and reports.

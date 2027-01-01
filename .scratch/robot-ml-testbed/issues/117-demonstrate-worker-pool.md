# 117 · Show the complete worker flow in the product

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Document setup and demonstrate the private pool through the actual website with reproducible offline fixtures.

**Blocked by** [115 · Approve and follow a private parallel campaign](115-workspace-pool-runs.md), [116 · Validate shared plugin installations on isolated workers](116-pool-plugin-trials.md)

**Status** Built locally, awaiting review. The [Chrome walkthrough](../../../docs/pool-walkthrough.md) used offline identities, a simulated model source and a scripted CPU worker. Both Linux isolation checks passed separately in a local Colima VM. Systemd installation and reboot, GPU execution and live model weight downloads remain unverified.

- [x] Show admin enrollment, a tester submitting a public model link, review and approval, three jobs running, a fourth waiting, cancellation and reuse. Include the isolated plugin flow or its explicit block.
- [x] Cover reproducible worker and image prerequisites, operator self-test, capacity, cache, cleanup, failed isolation, and troubleshooting. Keep the real shared site blocked unless isolated operation is verified.
- [x] Record which checks used synthetic workers, which ran on real isolated Linux, and which public-source or GPU tests remain pending. No spending, publication or live deployment.

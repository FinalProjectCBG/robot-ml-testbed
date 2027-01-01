# 112 · Run one approved test inside an isolated Linux worker

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Run an approved combination using only its pinned inputs in an isolated Linux environment and return its report, step logs and replay data.

**Blocked by** None (can start immediately)

**Status** Built locally, awaiting review. Both [Linux isolation checks](../../../docs/pool-walkthrough.md#separate-linux-isolation-checks) passed on the local Colima CPU worker image. Scripted tests also covered cleanup failures. Each worker host and image must pass both checks before shared execution.

- [x] Provide a worker-side isolation check and offline self-test. Fail closed without a supported Linux runtime, suitable local image and verified restrictions. No image pulls or network in the isolated process. Keep worker credentials, unrelated files, other users and backend inaccessible.
- [x] Through a documented worker boundary run the baseline, scenarios and controls with required resets. Use approved adapters and a private per-job directory. Enforce bounds on resources and artifacts, clean up on timeout and cancellation and expose only appropriate job outputs.
- [x] Prove denial and cleanup with offline fixtures. Separately report real isolation evidence if available. Never expose a fake mode to a production enrollee.

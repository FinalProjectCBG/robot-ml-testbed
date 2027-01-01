# 115 · Approve and follow a private parallel campaign

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Connect Workspace selection to enrolled workers. Approve once and follow each combination from preparation through private evidence.

**Blocked by** [112 · Run one approved test inside an isolated Linux worker](112-isolate-linux-jobs.md), [113 · Prepare and reuse verified public models](113-cache-model-revisions.md), [114 · Schedule fair jobs and recover capacity](114-schedule-pool-jobs.md)

**Status** Built locally, awaiting review. Offline Workspace tests used scripted workers to check approval, progress, cancellation and private results. Runs on isolated Linux workers with live model downloads or GPU execution remain unverified.

- [x] Preview exact compatible combinations, missing capabilities and reasons. Keep impossible work out of the queue and require explicit partial approval. Recheck the exact approved inputs, resources, account and permissions before dispatch. Only an affected invalid job stops.
- [x] Connect worker preparation, isolation and scheduling end to end. Never requeue between scenarios. Show progress, queue reason, time left, cancellation for a job or all, revision and reuse status. Keep approved order, separate baselines, completed results and private report, step log and replay links. Do not score infrastructure failures or incomplete work.
- [x] Enforce eight-hour session lifetime and activity during preparation, queueing and execution. Revoke access and stop unfinished work on sign-out, suspension, role change, expiry and restart. No user-visible machine data, credential paths or operator-only features. No execution without isolation.

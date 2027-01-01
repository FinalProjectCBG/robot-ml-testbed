# 116 · Validate shared plugin installations on isolated workers

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Let admins and moderators complete the existing trust review through an eligible isolated worker before enabling executable plugins.

**Blocked by** [112 · Run one approved test inside an isolated Linux worker](112-isolate-linux-jobs.md), [114 · Schedule fair jobs and recover capacity](114-schedule-pool-jobs.md)

**Status** Built locally, awaiting review. Browser and HTTP tests used scripted workers to check trust review, activation and failure handling. A separate [Linux check](../../../docs/pool-walkthrough.md#separate-linux-isolation-checks) ran an attack plugin trial and job in Colima containers and confirmed the plugin could not reach the test backend or read synthetic host and session markers.

- [x] Only a trusted review of an exact package may schedule its required attack or simulator checks. Inspect metadata without running code. The backend never imports executable additions or runs trials locally.
- [x] Require a successful isolated trial and recheck the exact reviewed revision, current session and permissions before activation. Lost, late, failed, changed, unauthorized and unavailable trials leave a package disabled.
- [x] Show status and useful safe failure details in Add plugin. Keep user permissions, admin-only task management and local operator behavior intact.

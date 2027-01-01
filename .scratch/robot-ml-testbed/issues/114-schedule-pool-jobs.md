# 114 · Schedule fair jobs and recover capacity

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Let enrolled workers claim compatible jobs fairly across accounts. Handle cancellations, lost assignments and cleanup without overbooking.

**Blocked by** [110 · Enroll and manage private pool workers](110-enroll-pool-workers.md)

**Status** Built locally, awaiting review. Tests exercised the worker protocol with controlled clocks and simulated capacity. GPU reservations were tested with synthetic reports. Execution on a real GPU remains unverified.

- [x] Rotate by account, oldest eligible job first. Check reported and admin limits against CPU, RAM, adapter, simulator, reference, GPU and GPU memory needs. Reserve each GPU exclusively and prefer cached revisions within the same turn. Distinguish busy and offline from incompatible. No executor or GPU during preparation.
- [x] Keep the reservation for the whole combination. Enforce one live assignment per executor across users and sessions. Heartbeats every ten seconds and expiry after sixty. Reject late results and retry once elsewhere only before execution. After start, mark lost work interrupted.
- [x] Cancel one job or the campaign. Stop and quarantine until cleanup is confirmed. Enforce session cancellation on expiry, revocation and restart. Exercise the actual worker protocol, managed capacity and failure paths with controlled clocks.

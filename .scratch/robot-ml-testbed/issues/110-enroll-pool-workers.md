# 110 · Enroll and manage private pool workers

GitHub task [#78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · [Spec](../../../spec/spec-78-worker-pool.md)

**What to build**

Let admins enroll Linux machines, inspect their health and capacity, and manage them without exposing the pool to testers.

**Blocked by** None (can start immediately)

**Status** Built locally, awaiting review. Offline tests covered admin controls, enrollment, revocation and recovery with a simulated worker and service manager. Installation and reboot on a Linux host running systemd remain unverified.

- [x] An admin can issue a single-use ten-minute code. Enrollment yields a distinct revocable worker identity. Expired, repeated and unauthorized requests fail. Do not persist or log raw credentials or enrollment codes.
- [x] Accept authenticated check-ins and reports of hardware, installed adapters, simulators and successful isolation and offline self-tests. Machines with failed checks cannot accept jobs. Keep the record across backend restarts. Require confirmed cleanup before returning lost capacity to service.
- [x] Show health, utilization, configurable limits and three default executors on a dedicated admin page. Allow pausing, draining, reducing capacity without killing work, safe removal and immediate revocation. Hide user work and restrict every route by role.

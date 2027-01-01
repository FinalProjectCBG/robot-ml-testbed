# Let enrolled workers claim approved jobs

In the shared testbed, an admin enrolls a worker on each machine using a one-time code. The worker asks the existing backend for compatible jobs. This keeps machine addresses, paths and credentials out of Workspace and leaves direct SSH access in the [local operator workflow](0005-agent-runs-approved-shell-commands-on-remote-machines.md).

Each runnable combination in a [reviewed campaign](0014-workspace-campaign-approval.md) becomes one job. Keeping its baseline, scenarios and controls on the same executor preserves common conditions for comparison. Before starting, the testbed can choose any eligible worker and rechecks that the approved inputs and permissions hold. Once started, the job keeps its reservation through all scenarios, required resets and cleanup. It never queues between attacks. Other combinations can wait or run in parallel. Cancellation, revocation, session expiry and safety limits remain in force.

Jobs belong to the [browser session](0013-account-identity-and-access.md) that approved them. Closing a tab leaves that session alive. Sign-out, loss of access, expiry or a backend restart cancels unfinished work. A later session needs a fresh approval. This sacrifices automatic resumption to preserve the existing lifetime of private work.

Only Linux workers that pass isolation checks may accept work. A trusted component contacts the queue and retrieves approved files. Each job runs separately with access only to its own approved inputs and outputs. Keep network access, credentials, account data and other sessions outside model and plugin processes. A failed isolation check blocks both jobs and plugin trials.

For normal Linux operation an admin runs [one installation command](../machine-pool.md#enroll-from-the-account-website) and enters the single-use code once. systemd loads the separate revocable identity encrypted with the host key and starts the worker at boot. Each reconnect requires confirmed cleanup and fresh isolation and offline checks. The service never resumes interrupted jobs or saves the enrollment code. Revocation stops automatic retries.

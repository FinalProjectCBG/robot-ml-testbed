# Private machines for parallel model tests

[GitHub #78](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/78) · Approved design · Implementation separate · Based on [the merged Workspace and account changes](https://github.com/FinalProjectCBG/robot-ml-testbed/commit/1b206fdf2e40e35b66b7daed6fb3332e16369fb8)

## Problem statement

The shared website can collect a campaign but cannot safely execute uploaded code on the account server. The operator workflow depends on named machines, manual model staging and explicit remote access. A tester needs to compare models without knowing machine details, and the lab needs predictable limits on its shared compute and disk space.

## Solution

A tester supplies a model by name, public link or small upload. They choose the simulator, environments, tasks and attacks in Workspace. The proposal identifies the exact model revision, size, combinations and exclusions. The tester approves once. They never choose a machine, enter credentials for it or use a terminal.

A comparison of two models on two tasks in two environments creates eight jobs when all pairs are compatible. Each job keeps its baseline, selected attacks, faults, references and controls together. Six scenarios in one combination still use one executor. Explicit pairings narrow the set. A partial proposal needs explicit approval. An empty proposal cannot run.

A compatible machine that is busy or temporarily offline can accept the job later. In the meantime the job stays queued. A missing capability excludes the affected combination before approval. Tell the tester what their model or simulator requires. Keep machine names, addresses, paths, credentials, other users’ work and pool inventory out of tester-facing responses, including chat, logs and reports.

## User stories

1. As a tester, I can paste a public model link or choose a named model so I can start from Workspace without setting up a machine.
2. As a tester, I can upload a small private policy without publishing it.
3. As a tester, I can choose among compatible checkpoints and review the exact revision, size and combinations before any weights are fetched.
4. As a tester, I can run several combinations under one approval while each comparison retains its own baseline and controls.
5. As a tester, I can approve a smaller campaign explicitly when some combinations cannot run.
6. As a tester, I can distinguish a busy GPU from an unsupported configuration without seeing the pool inventory.
7. As a tester, I can see progress and evidence for my jobs in the order I approved them.
8. As a tester, I can cancel one job without losing other results or cancel all remaining work.
9. As a tester, I can recognize an interrupted run without mistaking it for evidence against a model.
10. As a tester, I can reuse public weights and tell which revision ran even if the original link changes.
11. As an admin, I can enroll workers and reduce their capacity so the lab can reserve resources for other work.
12. As an admin, I can monitor, pause, drain or revoke a worker without reading private work.
13. As an admin, I can bound disk use and see whether resources support an approved model or simulator.
14. As a moderator or admin, I can review an executable plugin and require its exact version to pass isolated checks.
15. As an account holder, I can end access to my private work by signing out, including when a worker has lost contact.

## Implementation decisions

### Model selection and reuse

- Start with SmolVLA, compatible open-weight Transformers planners and NumPy control policies. Admins may offer preconfigured models by name. Keep direct NumPy policy uploads private to their browser session, with the existing 4 MiB limit on both uploaded and expanded data.
- Accept a public Hugging Face or GitHub repository, folder or file link. Discover supported checkpoints and ask the tester to choose only when there are several. Explain which adapter is missing for unsupported formats. Decline restricted repositories and models that need their own executable code. Use only approved adapters.
- Resolve the source, checkpoint and revision during review. Show the download size. A moving branch cannot change the approved revision. An explicit update needs fresh review. Fetch weights after approval.
- Give each machine its own admin-configurable 50 GiB model cache, shared across its executors. Reuse intact files after checking public access. For a new revision fetch only missing files where supported. Combine simultaneous requests for the same revision into a single download. Keep previous versions available to jobs using them.
- Account for downloads as well as stored files. Reject incomplete or damaged entries. Evict idle files in least-recently-used order, never files in use. Try another eligible machine before waiting for space. Reject downloads with no reliable upper bound and models that exceed every eligible budget before approval.

Prepare files before assigning an executor or GPU. Allow one active download per machine by default. Reserve space first and fetch only the approved data. A waiting job can use the completed download on that machine. When a user cancels a waiting job, stop a shared download only if no other job needs it.

### What an admin manages

Only admins can enroll machines and see the pool. The website issues a single-use code valid for ten minutes. An admin installs the worker on a Linux machine. Enrollment establishes a separate revocable worker identity. The worker must pass isolation checks and an offline self-test before it can request work. After disconnection or revocation, capacity stays unavailable until cleanup is confirmed. A revoked identity cannot claim new jobs. Each machine starts with three configurable executors. The admin sees its health, capacity and utilization. The admin can pause, drain before removal, revoke immediately or reduce capacity as running jobs finish. Managing the pool does not grant access to private prompts, files or results.

The worker reports CPU, RAM, GPUs, GPU memory, adapters and simulators. Admins can lower usable capacity. Approved profiles determine the combined requirements of model, reference model and simulator. Unknown requirements need admin review. Each GPU is reserved for one job. A machine with three executors and one GPU can also run two CPU jobs when enough CPU and memory remain.

### Scheduling and isolation

Rotate through accounts, choosing the oldest compatible job for each. Skip jobs waiting for unavailable resources so eligible work can proceed. Prefer a machine with a cache hit when doing so preserves the user’s turn. Apply capacity limits across all accounts and sessions.

Only workers that pass isolation checks can run tests or plugin trials. A trusted component requests work and fetches approved source files. Each job runs in isolation. The model and plugin processes have no network, backend access, credentials or access to another session. Keep the queue on the existing backend and use registered machines and their own disks. Do not provision paid services. The budget is $0.

Closing a tab alone leaves a job running. Signing out, losing access, session expiry or a backend restart cancels unfinished work. A new session requires new approval. Existing local operator tools remain private and separate.

### One uninterrupted job per combination

1. Resolve and review the exact inputs, prepare the approved files and wait for eligible capacity. Until execution starts, a different eligible worker can take the same approved job.
2. Immediately before starting, recheck the approval, access, files and machine requirements. If the approval no longer holds, stop only that job with a reason and offer a fresh proposal. Temporary shortages keep the job waiting. Losing the last eligible machine permanently requires a new review. Never silently substitute a different model or revision.
3. Reserve the executor and required resources for the full job. Start the simulator and model, then run the baseline, selected scenarios and controls back-to-back. Reset the environment and model as required for each trial. Keep the same reservation through completion and cleanup. Never return to the queue, reassign the job or repeat the proposal check between scenarios.
4. Continue with the pinned inputs if a newer version becomes available. Enforce cancellation, access revocation, worker loss, session expiry and safety or execution limits throughout. These checks remain active while a job is running.

For example, pickup and placement are separate jobs. Placement may run in parallel or wait for another executor. A waiting placement job cannot interrupt pickup between its attacks.

### Progress, cancellation and recovery

Show one row per combination in proposal order even if jobs finish out of order. Each row shows its current state, progress, remaining session time, any wait or failure reason, model revision, whether files were fetched or reused, and private links to available results, step logs and replay. Preserve completed results in the session. Label incomplete evidence and leave it unscored. Infrastructure failures do not count against a model.

A user can cancel one combination or the whole campaign. Remove waiting jobs immediately. Show active work as **Stopping** until cleanup is confirmed. Do not release an executor or reserved resources while an old process may still be running.

Workers check in every 10 seconds. After 60 seconds without contact the backend removes the worker from scheduling and the worker must stop its jobs locally. Reject late results from a lost assignment. Retry on another eligible machine at most once and only when execution is known not to have started. If the baseline or any scenario started, mark the job interrupted. Offer a new proposal requiring approval.

Queued, downloading and running jobs count as activity up to the session’s eight-hour maximum. Preserve existing execution time limits. Stop a stalled download after five minutes without progress. On expiry, end access immediately, cancel outstanding work and clean up. A worker must enforce expiry even if disconnected.

### Shared plugin review

After explicit trust approval, admins and moderators can send the required attack and simulator checks to an isolated worker. Enable only the exact version that passed. Leave executable additions disabled when no eligible worker is available. Only admins manage tasks. Keep metadata inspection free of executable code.

## Testing decisions

1. **Workspace and account website.** Use the browser and HTTP API with offline identities for all three roles. Exercise discovery, one approval, explicit partial coverage, corrections, missing references, cancellation, sign-out, role changes and expiry. Inspect results and direct file links from a separate session. Check that machine details and other users’ content are absent, including on failures.
2. **Backend and pool worker.** Use a controlled clock, local workers, recorded public-source responses and bounded temporary disks. Prove the three-executor limit across accounts, queue rotation, one GPU reservation per GPU, CPU progress while GPU work waits and exclusion from a CPU-only pool. Verify the same executor keeps every scenario of a combination even when another account is waiting. Check reassignment before execution, invalidation of one waiting job, interrupted starts, cleanup, recovery, stale results and the five-minute stall deadline. Test cache reuse, a moving branch, concurrent requests, damaged or partial entries, files in use, incremental updates and revoked access. Verify every active download counts towards the disk limit.
3. **Linux isolation.** Test an actual isolated job and plugin trial under controlled conditions. Check denial of access to the network, backend, account store, credentials, other jobs, other sessions and unapproved files. Exercise a failed isolation check and verify that execution stays blocked. Synthetic scheduling tests alone cannot establish worker isolation.

## Demonstration

Record the real website. Show an admin enrolling a worker and a tester submitting a model link, choosing combinations and approving the campaign. On one machine with three executors, show three compatible CPU jobs running and the fourth waiting. Cancel a running job and show the waiting one starting only after cleanup. Repeat a model selection and show reuse of the same revision. Use offline source fixtures and label them. Keep shared execution disabled until a separate real Linux isolation check passes. Report any outstanding real GPU and public-download checks explicitly.

## Out of scope

In-product terminals, machine selection by testers, running code from linked repositories, private or gated model sources, shared cache storage across machines, shared GPUs between simultaneous jobs, persistent user history, resuming work in a later session and paid infrastructure. Live Cognito verification stays with [#71](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/71). Real OpenVLA calibration stays with [#40](https://github.com/FinalProjectCBG/robot-ml-testbed/issues/40).

## Related decisions

[Campaign approval](../docs/adr/0014-workspace-campaign-approval.md) · [Account access](../docs/adr/0013-account-identity-and-access.md) · [Enrolled workers](../docs/adr/0015-shared-machine-pool.md) · [Approved model revisions](../docs/adr/0016-approved-model-revisions.md)

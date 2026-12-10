# Round 2 spec review

Diff 48a3aec...HEAD (3527c85) checked against the spec and tickets 40-46. TRIAGE items and the open decision on time limits for approved commands are left out.

**Verdict: APPROVE WITH CHANGES. Stories met: 85 of 88.** All nine new remote-machine test files pass.

## Must-fix

1. **(c) Wrong: step logs are cut short when copied back (stories 68 and 88).**
   - Spec: "report and step logs copied back to my computer" and "the same report as the same request run locally".
   - Each poll reads at most 1 MB of a log (remote_job.py:36, 258-263).
   - `_follow` returns at "done" without reading the rest (remote_runs.py:293-304). `_trace` uses only the local copy (remote_runs.py:257-263).
   - A VLA log is "a few MB" (frames.py:13), so a fast scenario's log is cut silently. This changes the step logs and anomaly analysis.
   - Reproduced (round2/spec_probe/drain.py): a 2 MB, 220-step log came back as 116 steps.
   - Fix: after "done", poll until no log has new bytes, or read the full logs in `collect`. Test a log over 1 MB.

2. **(a) Partial: a remote run has no live view while it runs (story 79).**
   - Spec: "the live view to follow a remote run a few seconds behind".
   - While it runs, the page only counts steps (index.html:503, 527-538).
   - The arm, VLA and plan drawings play from `scenario` events (index.html:593-610). For a remote batch, run_request sends those only after `runtime.run` returns.
   - The logs are already mirrored to `live/` on every poll, so the current scenario's view can be drawn from there.

## Minor

- **Possible scope creep (stories 18-19):** proposing a command marks every older waiting command "replaced" (commands.py:115-117).
  - If the agent proposes two commands in one turn, only the last can run.
  - Fetch replaces an agent command the user has not answered.
  - The spec only says an "old or edited command" runs nothing. Confirm the reading.
- **Fragile:** a step-log line over 1 MB stops that log's mirror for good (remote_job.py:261).

## Met

- **Stories 1-10, registry and survey:** batch-mode ssh, the `ssh <host>` hint, the scheduler override, a missing numpy flagged.
- **Stories 11-14, read-only tools:** folder checks after symlinks and `..`.
- **Stories 15-25, command approval:** digest, one run per approval, ⚠ line, output capped, blanked and marked untrusted, secret values refused.
- **Stories 26-41, processes:** started once, the baseline with its own process, crash and start-up failure handling, recipe fixes with old and new lines, nothing retried.
- **Stories 42-47, time limits:** all required; a missing job wall time is refused when proposed.
- **Stories 48-62, run interview and history:** `check_proposal` enforces the answers, the reference limits and the history order; history uses the same hash only.
- **Stories 63-67 and 70-78, Slurm and folders:** a folder per run, secrets through the environment, lost-job handling, fingerprint and hash cache, Cancel run.
- **Stories 80-87:** live views per model type, fake ssh and Slurm, the optional real-machine test.

No other scope creep.

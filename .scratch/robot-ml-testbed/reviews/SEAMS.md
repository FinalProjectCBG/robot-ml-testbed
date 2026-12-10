# Agreed test seams (confirmed by the user 2026-12-10)

Tests are written only at these two seams. Both already exist; no new seam is added.

## Seam 1: test request in, report out
`testbed.run_request(request, ...)` (prior art: tests/test_request_seam.py, tests/test_ssh_runtime.py).
- Catches: model/environment process protocol, wrapper, launch recipes, the four time limits, start-up failure, mid-run crash, scheduler (submit/queue/cancel/lost job), output folder, copy-back, remote hashing + fingerprint, scenario choice from history, local == remote report.
- Fake remote machine: the existing fake `ssh` first on PATH (tests/test_ssh_runtime.py), extended with fake `sbatch`/`squeue`/`scancel` that keep job state in files. Tiny Python model/environment programs stand in for real ones.
- Misses: real cluster behaviour (optional test, skipped unless an env var names a registered remote machine).

## Seam 2: the chat UI's HTTP API with a scripted LLM
(prior art: tests/test_chat_ui.py, tests/test_chat_agent.py, tests/test_live_view.py)
- Catches: read-only tools inside allowed folders (symlink and `..` escapes), survey, Machines panel data, command approval (one approval = one exact command once; stale/edited/replayed runs nothing; secrets blanked), run interview form + "let the agent decide" + saving to the model record, progress stages, Cancel run, live-view shapes, Fetch via command approval.
- Misses: the page's drawing (cards, form, live views) — checked by hand in the browser preview, as in ticket 39.

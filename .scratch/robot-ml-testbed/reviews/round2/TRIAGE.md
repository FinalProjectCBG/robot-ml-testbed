# Round 2 triage (lead)

Sources: STANDARDS.md, SPEC.md, BUGHUNT.md, TESTEXAM.md (test examiner section added when it reports), USER_DECISIONS.md.
Repros for BUGHUNT items: round2/scratch/test_r2_*.py and r2_safetensors_shape_strings.py; spec repro: round2/spec_probe/drain.py.

## Must-fix — FIXER D (remote run copy-back, live view, job robustness)
Files mostly: testbed/remote_runs.py, testbed/remote_job.py, testbed/frames.py, testbed/chat_ui.py, testbed/ui/index.html.
- D1 = SPEC must-fix 1 = BUGHUNT R2-01 (high): step logs cut to ~1 MiB on copy-back. After "done", keep reading until no log has new bytes (or read the full logs in collect). Also a single step-log line over 1 MiB must not stall the copy for good. Test with a log over 1 MiB and one line over 1 MiB.
- D2 = SPEC must-fix 2 (story 79): live view of a remote run while it runs, drawn from the step logs copied to live/ on each poll (arm / vla / plan views as for local runs), a few seconds behind.
- D3 = R2-03 (medium): a bad stages.jsonl line (non-JSON, or no "number") must not end the run as "lost contact" or raise out of run_request; MachineJob.run must cancel the job on any exit path (try/finally).
- D4 = R2-07 (low): a non-JSON line in a remote step log must not stop the report being written or leave the live folder behind.
- D5 = R2-08 (low): stage events and the live step-log mirror are blanked of secrets on this computer, like report.json.
- D6 = STANDARDS must-fix 1: "may still be in the queue" -> wording without "queue" (GLOSSARY, Scheduler).

## Must-fix — FIXER E (read scope, commands, secrets, prompts)
Files mostly: testbed/remote_read.py, testbed/commands.py, testbed/machines.py, testbed/agent.py, testbed/secrets.py.
- E1 = R2-02 (medium): a symlink inside an allowed folder (e.g. ~/models/scratch -> ~) widens the read scope. Resolve real paths remotely before the folder check and refuse/list them like B10 ('/', home, ~/.ssh), also when saved into model records.
- E2 = R2-04 (medium): Fetch must save at most the size shown on the card (bounded read, refuse links swapped after listing).
- E3 = R2-05 (medium): secret trimming after a cut must use the JSON-escaped length (non-ASCII secrets), no part of a secret shown.
- E4 = R2-06 (medium): model / simulator error output passed to the agent in the explain prompt is marked untrusted, and planted text is not appended to the shown explanation as if it were the agent's.
- E5 = R2-09 (low): the remote safetensors reader validates shapes (ints only, sane total) before allocating.
- E6 = USER decision (USER_DECISIONS.md, B04): approved commands (run_command / Fetch) run inside the remote time limit wrapper (`_limited`); the card shows the exact wrapped line and the approval digest covers it. Update the existing exact-line assertion to the wrapped form only. Add a line to ADR 0005.
- E7 = STANDARDS judgement 1 promoted (user-facing wrong text): agent.py:425 card text and machines.py:192 docstring say the fingerprint is (path, size, modification time); it is now also inode and ctime.

## Must-fix — test gaps
(from TESTEXAM.md when it reports; missed mutations go to the fixer owning that file)

## Judgement (to the user, not into code)
- Duplicated "path inside folder" check (4 places); duplicated secret refusal (3 places); 4th MIN_LENGTH secret filter.
- CODE_CHECK (remote) and code_digest (local) must match byte for byte, untested coupling.
- remote_job starts two ways (runpy inside CODE_CHECK vs. a second Python in batch); commit 9acf5fd message overstates.
- fingerprint field "inode" means two different things (file vs folder).
- `(self.machines or {}).get(...)` repeated 4 times in ApprovalGate.
- processes.py calls JsonLinesProcess._kill() from outside.
- PNG data-URL regex in chat_ui.py and index.html (fine if intended as defence in depth).
- Made worse since round 1: third copy of Popen+killpg in machines.call; MachineJob.code_check set outside __init__; Slurm state lists split (ALIVE vs ENDED).

## For the user (changes a decided item)
- commands.py marks every older waiting command "replaced" when a new one is proposed: two commands in one agent turn -> only the last can run; pressing Fetch replaces an unanswered agent command. Spec only says an old or edited command runs nothing.

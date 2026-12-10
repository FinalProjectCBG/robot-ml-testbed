# Where the remote-machines review loop stands (2026-12-10)

Integration branch: feat/remote-machines. Fixed point for reviews: 48a3aec.
Round 1: all must-fix items fixed by fixers A, B, C and merged (suite 666 passed, 2 skipped).
Round 2: STANDARDS.md, SPEC.md, BUGHUNT.md are complete. TESTEXAM.md was NOT finished
(the examiner was stopped for the move to the cloud; partial mutation results in round2/results*.jsonl).

Next:
1. Re-run the round-2 test examiner (mutation tools in round1/tools and round2/tools).
2. Triage round 2 into round2/TRIAGE.md. Must-fix candidates:
   - BUGHUNT R2-01 (= SPEC must-fix 1): step logs cut to ~1 MiB on copy-back.
   - SPEC must-fix 2: no live view of a remote run while it runs (story 79).
   - BUGHUNT R2-02..R2-09 (symlink widens read scope; bad stages.jsonl line orphans job;
     Fetch unbounded; escaped-secret cut leak; untrusted stderr in explain prompt;
     bad step-log line -> no report; stage events not blanked; safetensors shape alloc).
   - STANDARDS: "queue" wording in remote_runs._follow; stale fingerprint text in
     agent.py:425 (card) and machines.py:192 (now path+size+mtime+inode+ctime).
   - User decision in round2/USER_DECISIONS.md: wrap approved commands in a remote time limit,
     card shows the exact wrapped line.
   - For the user: commands.py marks older waiting commands "replaced" when a new one is proposed.
3. Fixer, then round 3 with fresh reviewers; stop after two clean rounds (max 3 fix rounds).
4. Then update tickets 40-46, UI hand-check, tickets 47 and 48.
Repros run with: PYTHONPATH="$PWD:$PWD/tests" python -m pytest -q -p no:cacheprovider .scratch/robot-ml-testbed/reviews/round2/scratch/<file>

Do NOT start tickets 49 (drop-in plugins) or 50 (multi-team): the user said "dont do tickets 49 and 50 yet"; both need grilling first. Their files are notes only.

## Paused 2026-12-10 (user took the Mac)
The round-2 test examiner was stopped again before finishing (user: "ok stop than and save the progress").
Resume it FIRST, before triage or any fixer, from round2/resume/ (results, id lists, tools):
skip every mutation id already in round2/resume/res*.jsonl and in round2/results*.jsonl; run only the rest.
Do not stop it for anything else without asking the user.

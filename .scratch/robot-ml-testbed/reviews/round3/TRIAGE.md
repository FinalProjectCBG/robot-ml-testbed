# Round 3 triage (fix round 3 of 3, the last the loop allows)

Code under review: 452f913. Reports: STANDARDS.md, SPEC.md, BUGHUNT.md, TESTEXAM.md (examiner items added when it reports).

## Lead decision (user asleep; flagged in NEXT.md for the morning)
R3-01/R3-02 assume a hostile model writing into its own run folder. A real defence needs the model in a sandbox (other user/container), which is new scope. Decision: no sandbox now; that question goes to the user. Must-fix now are the robustness parts: a bad or forged file never crashes the run, never leaves the job running, never leaves live/ behind, and the job's end is taken from the scheduler/process, not from status.json alone.

## Fixer F — remote runs (testbed/remote_runs.py, testbed/remote_job.py, tests/test_remote_runs*.py, conftest/fixtures)
- F1 (R3-01 robustness): a result.json that is not the expected shape makes that scenario an error with a clear reason; no KeyError out of run_request; live/ removed; report written.
- F2 (R3-02): status.json "done" while the job is still alive (scheduler/process says so) does not end following; whatever ends following, a job still alive is cancelled before run_request returns.
- F3 (R3-03): the copy-back drain after the job ends is bounded (time and/or poll count) with a pause between polls, and Cancel stops it.
- F4 (R3-05): submit is inside the cancel-on-error try; a lost submit answer (ssh 255 after start) leads to a cancel attempt of any job that started, and the message says so.
- F5 (R3-06): each poll answer is bounded (MAX_POLL_BYTES holds, a line longer than the cap is cut/marked, not re-read in full each poll); no quadratic copying.
- F6 (R3-07): the live mirror blanks secrets in escaped forms too (same forms the report blanks), before the live view decodes anything.
- F7 (R3-13): the remote fixture teardown also kills processes a model detaches into its own session (e.g. track by a marker env var or the job's run folder).
- F8 (standards must-fix): remove "queue" for Slurm in `_lost` (remote_runs.py:393, user-visible) and the comment at :315. Use "is no longer known to Slurm" or similar.

## Fixer G — machines, commands, Fetch, agent (testbed/machines.py, commands.py, chat_ui.py, agent.py, remote_read.py, ui/index.html only if needed)
- G1 (spec must-fix, story 21): a command stopped by the remote time-limit wrapper (exit 124 from the Python watchdog, 137 from `timeout -s KILL`) is reported as timed_out; the time-limit test must pass under load (`-n auto` while the machine is busy) and on a Mac without `timeout`.
- G2 (R3-04): a remembered allowed folder / model location is looked in only if it still resolves to the real path recorded when it was allowed; a change refuses with a clear reason. Also refuse credential folders (~/.docker, ~/.aws, ~/.kube, ~/.config/gcloud, ~/.gnupg, ~/.netrc, ~/.ssh) by resolved path.
- G3 (R3-12): the ~/.ssh / credential-folder refusal ignores case.
- G4 (R3-08, R3-09): Fetches never share a local temp name (unique temp per Fetch) and never overwrite or delete an earlier fetched file; two same-named Fetches get distinct saved names.
- G5 (R3-10): process error text in the explanation is fenced with a start and end marker the text itself cannot forge (e.g. escape/neutralise the marker inside it), and appended once.
- G6 (R3-11): a model-chosen file name on a Fetch card is shown quoted as data (newlines and control characters escaped), never woven into testbed sentences.
- G7 (standards #7, verify first): a machine whose `python` is an absolute path must not make every Fetch card show a "Touches …" warning. If a test shows it does, fix; if not, report no_change_needed.

## Judgement (to the user, not fixed): standards round 3 items 1–6, 8, 9 (duplicate `_json_or_none`, 4 kill paths, double folder check, `too_wide` naming, `command_digest` docstring/glossary text, `live.still` naming, inode wording for folders, index.html view-choice comment).
## For the user: hostile-model sandbox (R3-01/02); "replaced" waiting commands (from round 2); early-stopped runs skip the final drain (spec minor).

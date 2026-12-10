# Round 3 spec review

I checked the diff `48a3aec...HEAD` (452f913) against the spec, tickets 40-46 and USER_DECISIONS.md.

**Verdict: APPROVE WITH CHANGES. 87 of 88 stories met.** Round 2's unmet stories (68, 79, 88) are closed.

## Must-fix

1. **(c) A stopped command is reported as not timed out (story 21; decision B04).**
   - Spec: "commands to stop after a time limit, so that a stuck command doesn't hang the chat".
   - `test_command_approval.py::test_a_command_is_stopped_at_its_time_limit` fails at HEAD: in the `-n auto` run and in 3 of 3 runs alone.
   - The result is `exit_status 124, timed_out False`: the remote WATCHDOG (machines.py, `sys.exit(124)`) ended the command before the local limit did.
   - The command did stop, but the agent hears "exited 124", not "stopped at its limit".
   - Fix: treat 124 (or 137 from `timeout -s KILL`) from the wrapped line as `timed_out`, or find out why the remote side ends first. Make the test pass on a machine with no `timeout` command, where the Python watchdog runs.

## Closed since round 2

- **68 / 88, step logs copied back whole.** `_drain` polls after done, failed or ended, and a line over 1 MiB is sent alone. The rerun probe (round3/spec_probe/drain.py) got 220 of 220 steps, and 20 of 20 with one 3 MB line.
- **79, live view while the job runs.** `followStepLog` → `live.drawStill` draws the declared view from `live/` every 3 s, and an HTTP-API test covers it. I did not check the drawing in the browser.
- **B04.** The card shows the wrapped `line`, and the digest covers it. Exactly that line runs.

## Minor

- **(a) Story 68 on early stops.** A run that is cancelled, goes over its no-scheduler wall time or loses contact skips `_drain`. Its logs are only as complete as the last poll.
- **(b) Still a user question (TRIAGE).** A new command marks every older waiting one "replaced". The spec only says an "old or edited command" runs nothing.
- **(b) Harmless.** The fingerprint adds inode and ctime to "path, size and modification time". Fetch is capped to the size on its card.

## Counts

- Stories: 87 met, 1 partial (21), 0 missing.
- Scope creep: 1 open user question.
- Tests (18 remote-feature files): 310 passed, 1 failed, 1 skipped.

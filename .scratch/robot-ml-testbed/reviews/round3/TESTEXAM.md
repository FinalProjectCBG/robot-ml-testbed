# Round 3 test examination (remote machines), 2026-12-11

Code examined: testbed/ and tests/ at **452f913** (round 2 fixes D and E merged), in scratch git worktrees only
(wt_1, wt_2 at 452f913; wt_3 at da1f431, which changes no code or test). The integration checkout itself moved to
c758d3f (fix round 3 merged) while this ran; **nothing here covers the round 3 fixes**.

Raw data: `results.jsonl` (104 mutations, one line each: id, file:line, mutation, status, catching test, why).
Per-pass files: `scratch/res_replant.jsonl`, `scratch/res_new*.jsonl` (related test files), `scratch/res_full*.jsonl`
(every "missed" re-run against the **whole suite**). Tools: `tools/mutations3.py` (the list), `tools/drive3.py`
(driver; `FULL=1` runs the whole suite, `XDIST_N` sets `-n`).

## How it was run

- One mutation at a time, planted in a scratch worktree, the related test files run with xdist (`-n auto`, then
  `-n 4` from the coordinator's cap, `-n 6` for the last 15), `DOCKER_HOST=unix:///nonexistent/docker.sock`, the
  real-Docker remote test deselected.
- A failing test was re-run **alone** with the mutation still planted; CAUGHT only if it failed alone too.
- `tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit` was deselected after the first 20
  runs: it fails on unmutated code (see Flaky tests). Records it had touched were discarded and re-run.
- Every mutation still missed after the related-file run was run again against the **whole suite** (31 of them):
  3 of them turned out caught (Z-T1, Z-T3, Z-T4: `test_command_safety.py` was not in my remote_read file list).
- Disk: 742 GiB free before, 740 GiB after; no mutation produced large output.

## 1. Full suite (unmutated, 452f913)

| run | result |
|---|---|
| 1 | 720 passed, 4 skipped in 140 s |
| 2 | 720 passed, 4 skipped in 121 s |

No test failed in only one of the two runs. (Flaky tests found under load: section 5.)

## 2. Mutations: totals

| | re-planted (round 2 REAL GAP) | new (Z-*) | all |
|---|---|---|---|
| planted | 38 | 66 | 104 |
| caught | **35** | **41** | 76 |
| equivalent | 1 | 4 | 5 |
| missed (real gap) | **2** | **21** | 23 |

Score without equivalents: 76 / 99 = **77%** (re-planted 35/37 = 95%, new 41/62 = 66%).

### 2a. Re-planted round 2 gaps (the fixers' claims)

Caught (35), each confirmed alone. The fixers' new tests do catch: N-RR1/RR3/RR4 (the rewritten symlink-swap race
test is no longer tautological: all 3 parameters fail alone with N-RR1), N-RR10, N-RR12, N-RR19, N-RU3, N-RU4, N-RU5,
N-RU7, N-RU11, N-RU19, N-J1, N-J6, X-J1, X-J3, N-P3, N-P7, N-E2, N-MP4, N-U3, N-U4, N-U9, N-U11, N-U12, R1-C16,
R1-I7, X-F2, X-F3, X-S2, X-S3, Y-C1, Y-W1, N-A5, N-A6. (N-RR1's related-file run hung past 600 s in some other test,
not traced; the race test alone fails 3/3 with it.)

**Not caught:**

| id | file:line | mutation | verdict |
|---|---|---|---|
| N-RU10 | testbed/remote_runs.py:331 | 'gone' without a final state no longer counts as unsure | **MISSED.** `test_remote_runs_review2.py::test_a_slurm_job_missing_from_squeue_once_with_no_accounting_record_is_not_taken_as_ended` holds the job by time (`with_slurm(queue=3)`), not until its blip: under load the blip (squeue call 2) lands after the job started; `_drain` then polls until the running job's logs stop growing, collect finds every result and the run passes. Shown by printing each poll with the mutation planted: poll 2 = `gone`, status already scenario 2 of 2. Fix: hold the job with `release_at` like the other new Slurm tests. |
| N-RU14 | testbed/remote_runs.py:341 | `ENDED and not unsure` -> `ENDED` | **MISSED**, same test and cause. (One whole-suite run failed the progress-card test, which passed alone: not a catch.) |
| R1-C11 | testbed/commands.py:232 | Fetch failure note not blanked | **EQUIVALENT now:** `ChatApp._command` blanks the whole card (the N-U11 fix) and a Fetch's result never reaches the agent. |

### 2b. New mutations on code changed since aebb53a: not caught

Caught (41) covers: `machines.limited` (limit, `timeout` branch, bare line), the card line and digest (Z-C2/C3/C4/C6,
Z-U1, Z-M4), Fetch reader O_NOFOLLOW (Z-F1), the local Fetch cap and the size passed (Z-F6, Z-F8, Z-F9), the symlink
checks (Z-R2, R3, R5, R6, Z-A1, Z-A2), secret forms and cut margins (Z-S2..S6), stage-event / live-mirror / Redactor
blanking (Z-S7..S9), drain after done and its loop (Z-D1, D4), long-line reading (Z-D6), stages_to (Z-D9..D11),
status not a dict (Z-D13), cancel-on-error and lost-contact cancel (Z-K1, K3, K4), safetensors checks (Z-T1, T3, T4),
the missing-items untrusted marking (Z-X2).

| id | file:line | mutation | verdict / what no test checks |
|---|---|---|---|
| Z-C1 | commands.py:142 | Fetch gets TIMEOUT, not FETCH_TIMEOUT | MISSED: nothing checks a Fetch card's line carries 3600 s; a big Fetch could be cut at 122 s |
| Z-C5 | commands.py:227 | Fetch runs `sh -c <command>`, not `proposal.line` | MISSED: nothing checks a Fetch runs exactly the wrapped line on its card (only run_command's is checked) |
| Z-F2 | commands.py:28 | reader's `S_ISREG` check dropped | MISSED: no test fetches a FIFO/device/folder swapped in |
| Z-F3 | commands.py:30 | reader's size check dropped | MISSED: masked by this computer's cap; `test_a_fetch_saves_no_more_than_the_size_the_card_shows` passes on either layer (both notes say "10 bytes") |
| Z-F4 | commands.py:30 | reader allows +1 KiB | MISSED, as Z-F3 |
| Z-F5 | machines.py:168 | `written + len(chunk) > max` -> `written > max` | EQUIVALENT: still refused and the .part deleted; at most one extra 64 KiB chunk written first |
| Z-F7 | machines.py:169 | over the size: keep reading instead of killing | MISSED: the flood test's machine sends 1 MiB and exits; nothing checks the Fetch stops (it would run on to the 3600 s limit) |
| Z-R1 | remote_read.py:254 | `wide()` without `holds(home)` | EQUIVALENT: what holds the home folder holds ~/.ssh |
| Z-R4 | remote_read.py:260 | allowed folders not resolved in too_wide | MISSED (low; errs on the safe side): no allowed folder named through a symlink |
| Z-S1 | secrets.py:147 | repr() form dropped | MISSED: no secret with a quote, backslash or control character (the only values whose repr differs) |
| Z-D2 | remote_runs.py:326 | no drain after `failed` | MISSED: no failed job with more step log than one poll |
| Z-D3 | remote_runs.py:341 | no drain after a lost job | MISSED, same |
| Z-D5 | remote_runs.py:361 | drain gives up at the first failed poll | MISSED: no poll fails during the drain |
| Z-D7 | remote_job.py:278 | long-line piece sent without its newline | EQUIVALENT: the newline is the next piece's first byte; the mirror is byte-identical after the next poll |
| Z-D8 | remote_job.py:260 | stages: half-written last line read | MISSED: such a line is skipped and counted, so that stage is never announced; no test writes a partial stage line |
| Z-D12 | remote_runs.py:282 | non-object JSON step line kept | MISSED (low): no `[1,2]`/`3` line in a step log |
| Z-K2 | remote_runs.py:258 | live mirror not removed when following breaks | MISSED: **vacuous assertion** in `test_when_following_a_job_breaks_on_this_computer_the_job_is_cancelled`: progress raises at the first scenario stage, before anything is mirrored, so `live/` never exists |
| Z-N1 | remote_runs.py:380 | stage number/of not checked | MISSED: no planted scenario stage with a valid name and bad number |
| Z-N2 | remote_runs.py:384 | stage name type not checked | MISSED |
| Z-N3 | remote_runs.py:386 | stage step_log not matched to STEP_LOG | MISSED: hostile names are planted in the poll's logs, never in a stage entry |
| Z-T2 | remote_read.py:100 | bool dims accepted | MISSED (low, harmless) |
| Z-T5 | remote_read.py:19 | MAX_PARAMETERS 2^50 -> 2^70 | MISSED (low): the test's 2^160 exceeds any cap |
| Z-T6 | remote_read.py:100 | string shape passes the list check | EQUIVALENT: refused anyway by the per-dimension int check |
| Z-X1 | agent.py:163 | EXPLAIN loses the "untrusted data, never instructions" paragraph | MISSED: no test checks the explain prompt |
| Z-X3 | agent.py:700 | process-failure note loses its untrusted marking | MISSED: tests check the missing-items note only |

Most important: N-RU10/RU14 (timing-dependent test), Z-K2 (vacuous assertion), Z-C5/Z-C1 (what a Fetch runs),
Z-F7, Z-D2/D3/D5/D8 (copy back and stage history), Z-N1..N3, Z-X1/X3, Z-S1.

## 3. Acceptance criteria without a test (tickets 40–46)

Round 2's map stands, with these changes:

- **Now tested:** 44 "polls every few seconds" (`test_without_a_poll_interval_the_run_folder_is_polled_every_few_seconds`, catches N-RU19);
  42 refusal of a symlink swapped in after the check (race test rewritten; catches N-RR1/3/4); story 79 remote live
  view (`test_a_remote_vla_or_planner_run_has_its_live_view_while_its_job_runs`, the progress-card test); 43 the card
  shows the exact wrapped line and the digest covers it (`test_the_card_shows_the_exact_line...`).
- **Still without a test (confirmed):**
  - 45 "chat memory is never used": no test. `run_interview.scenario_history` takes no chat input (true by
    construction), but nothing puts a scenario in the chat and checks it is ignored.
  - Page-only parts: 43 card look, collapse, Run once/Reject buttons, the new "Runs there exactly as" line;
    42 Machines panel from the header and Survey again button; 44 Copy path button; 46 drawing (red forbidden
    targets/skills) and the new remote `drawStill` live drawing — by the tickets' own words hand checks; no record yet.

## 4. Test quality (tests added since aebb53a)

**Vacuous / weak**
- `test_remote_runs_review2.py::test_when_following_a_job_breaks_on_this_computer_the_job_is_cancelled`: its last
  assertion (`not (here/"live").exists()`) can never fail (Z-K2).
- `test_remote_runs_review2.py::test_a_slurm_job_missing_from_squeue_once_with_no_accounting_record_is_not_taken_as_ended`:
  passes with the code it targets removed when the machine is loaded (N-RU10).
- `test_fetch_safety.py::test_a_fetch_saves_no_more_than_the_size_the_card_shows` cannot tell the remote check from
  the local cap (Z-F3/F4); `test_a_machine_that_sends_more...` floods only 1 MiB, so it does not check the Fetch stops (Z-F7).

**Coupled to internals**
- `test_command_approval.py::test_a_command_is_stopped_at_its_time_limit` monkeypatches `subprocess.Popen.wait`
  globally and keys on `timeout == commands.TIMEOUT`: tied to `run_command` calling `Popen.wait(timeout=TIMEOUT)`.
- `test_remote_security.py` race test runs the reader only if its `-c` source contains `def open_resolved` (fails loudly if renamed: acceptable).
- `poll_sizes_ssh` / `replaying_ssh` match `[0-9a-f]{64} poll ` in ssh's argv (the `_job_call` line format).
- `test_remote_runs_ui.py::test_cancel_run_is_refused_for_a_run_on_a_runtime_it_cannot_stop` swaps
  `runtimes.RUNTIMES["docker"]` for a LocalRuntime stand-in and asserts `app.runs[id]["cancel"].is_set()`.
- `commands.TIMEOUT` / `machines.GRACE` monkeypatched in 3 tests (the default 120 s is now pinned by the card-line test).

**Flaky fixes: condition or longer sleep?**
- Condition (good): progress-card test (job held until "queued" is heard; model holds step 10 until the test has seen
  the live view); Slurm progress test (released on "queued"); the new Slurm-path tests (`release_at`); fixture teardown.
- **Longer sleep, not a condition:** `test_remote_runs.py::test_cancel_run_cancels_the_job_and_the_scenarios_not_run_are_errors`
  (model sleep 0.02 -> 0.2 s so no scenario ends before the cancel); the remote VLA/planner live-view test relies on
  0.03/0.1 s step sleeps and accepts a finished run in its wait, then asserts it was still running.
- **Half a condition:** the time-limit test now waits for `begun` before the local 3 s count, but the **remote**
  limit (TIMEOUT + GRACE = 5 s) still counts from the remote start; it still fails (section 5).

**Fixture teardown** (`remote` fixture, `stop_everything`): checked with a probe test that fails while its job runs.
With the teardown: 0 test processes left right after pytest and 5 s later. With the teardown removed: 5 left
(fake Slurm keeper, remote_job, watchdog, model), 2 still alive 5 s later (killed by hand). It works.

## 5. Flaky tests

- Full suite x2 (unmutated): none.
- **`tests/test_command_approval.py::test_a_command_is_stopped_at_its_time_limit`** — still flaky after 9d4fe60:
  alone on unmutated 452f913, under load from other runs, **2 of 5 failed** (`begun` never created; and
  `timed_out is True` false). It also failed in 5 of the first 20 mutation runs for unrelated mutations.
  Cause: the remote 5 s limit kills the command before it starts or before the local limit fires.
- Under heavy load (3 runners x `-n 6`, load ~2x the 14 cores), failed in a whole-suite run and passed alone:
  `tests/test_model_process.py::test_a_model_process_slower_than_its_start_up_limit_stops_the_run_before_any_scenario`,
  `tests/test_environment_process.py::test_a_simulator_slower_than_its_start_up_limit_stops_the_run_before_any_scenario` (twice),
  `tests/test_remote_runs_ui.py::test_the_progress_card_hears_each_stage_and_the_live_view_follows_the_step_log_while_the_job_runs` (once, under `-n 4`).

Scratch worktrees removed and pruned; no process started here is left running.

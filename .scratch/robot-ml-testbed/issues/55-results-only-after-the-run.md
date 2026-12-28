# 55: Show the results only once the run is done

**What to build:** While a run is going, the results pane shows the progress only (stage line, current scenario, queued/running state, Cancel run). The scenario results and their drawings (the arm, VLA, plan or timeline views) appear once, after the run has finished, as the smooth replay the page shows today at the end.

**Why:** User request (2026-12-11). Today the results are shown twice: once during the run, drawn from the live step logs, which is laggy (especially on a remote run, where the step logs arrive by polling), and again after the run, smoothly. Seeing them twice is confusing, and the laggy copy looks broken.

**This changes a decided item:** ticket 46 and spec story 79 (the live view of a run while it goes, including remote runs). After this ticket, the run is followed by its progress, and the drawings appear only at the end. Update the spec and tickets 44/46 to say so.

**Decided with the user:**
- During a run: progress only, no live drawings and no per-scenario results.
- After the run: the report, the explanation and the smooth replay, shown once.
- This applies to local and remote runs alike.

**Open points, decided by the lead (2026-12-11):**
- **Step-log polling.** Keep everything the report needs. The testbed still polls the remote run folder and copies the step logs back a poll at a time (`live/`); the report's step logs are made from that copy. The page's own polling of the growing step log (`followStepLog`, every 3 s, with the "step N so far" count) is **removed**: nothing else used it. The live-view address (`/api/runs/<id>/live`) stays: the replay after the run reads it, once per scenario. A remote run's "scenario" stage event no longer carries a `live/` step-log address, since nothing reads it.
- **Cancelled or failed run.** Once it has ended, it shows the results of the scenarios that have them, with the replay, as a finished run does, plus the existing notice: a cancelled run's report says "cancelled by the user" for each scenario it stopped; a failed run (state error) shows "The run failed: …".

**Blocked by:** none. If it lands before the ticket 48 video is recorded, the video shows the new behaviour.

## Acceptance criteria
Each criterion lists the tests that cover it (all under `tests/`). The page tests run in headless Chrome.

- [ ] During a local run, the results pane shows progress only: no scenario drawings and no per-scenario results.
  - `test_page_in_chrome.py::test_during_a_local_run_the_results_pane_shows_progress_only_then_the_results_once_after_it` (a model process held in its second scenario: no `.live` card, no outcome chip, no report, no step log asked for, and "The results show once the run has ended.")
- [ ] During a remote run (fake Slurm), the same: queued, running and stage lines only.
  - `test_page_in_chrome.py::test_during_a_remote_run_under_slurm_the_results_pane_shows_its_stages_only_then_the_results_once` (queued in fake Slurm, then "Scenario 1 of 2: baseline" with the job held: no drawing, no outcome, no step log asked for)
  - `test_page_in_chrome.py::test_on_a_remote_run_the_scenario_marked_current_is_the_one_its_stage_line_names`
  - `test_page_in_chrome.py::test_while_a_remote_run_copies_back_every_scenario_stays_marked_run_with_no_outcome` (found in code review)
  - `test_remote_runs_ui.py::test_the_progress_card_hears_each_stage_with_no_step_log_while_the_job_runs_and_the_live_view_reads_the_copy_back` (API: no scenario result and no step-log address while the job runs)
  - `test_remote_runs_review3_gaps.py::test_a_planted_stage_naming_a_step_log_outside_the_run_folders_step_logs_gives_the_page_no_step_log`
- [ ] Once the run has finished, the results, the report and the explanation are shown once, with the smooth replay.
  - the local and remote page tests above: after the run, each scenario's step log is asked for exactly once (the copied-back one for a remote run, never `live/`), one replay card, one report, the explanation said once
  - `test_remote_runs_ui.py::test_a_remote_vla_or_planner_run_has_its_live_view_once_its_job_has_ended` (VLA frames and the planner's view, read from the copied-back step log after the run)
  - `test_live_views.py` (all of it: each view's shape, read after the run)
- [ ] A cancelled or failed run behaves as decided under "Open", and is tested.
  - `test_page_in_chrome.py::test_a_cancelled_run_shows_the_scenarios_that_finished_once_it_has_ended` (Cancel run during the second scenario: nothing drawn before; after, the baseline (pass) replayed, the report with "cancelled by the user")
  - `test_page_in_chrome.py::test_a_failed_run_shows_the_scenarios_that_finished_and_its_failure_once_it_has_ended` (a run in state error, served by a stubbed API: its finished baseline replayed once, then "The run failed: …")
- [ ] The spec (story 79) and tickets 44 and 46 are updated, and tests that checked the live drawing during a run are updated to the new behaviour, not deleted.
  - Spec: "During and after a run", stories 79, 81, 83, the delivery order (44), "Live views" under Chat UI, "The page's drawing" and "Out of Scope".
  - Tickets 44 and 46: what to build, the test names, the screenshots, and a "Changed by ticket 55" note in their Status.
  - Tests changed, none deleted: `test_remote_runs_ui.py` (two tests renamed and turned to the new behaviour), `test_remote_runs_review3_gaps.py` (the planted step-log test), `test_page_in_chrome.py` (the ssh-run wording test still passes; new sentence checked by the local test), `test_live_views.py` (docstring).
- [ ] The page check (`reviews/ui-check/`) is re-run.
  - `reviews/ui-check/test_ui_check.py`: story 79 rewritten for the new behaviour (progress only while the job runs, no step log asked for, replay and report once after); the 46 checks now find their view in the replay after the run; the 404 exemption for `live/` polling is gone. Re-run: 9 of 9 pass; `results.jsonl` re-written; every screenshot re-taken; `UI-CHECK.md` updated.

## What changed
- `testbed/ui/index.html`, results pane and progress card only:
  - the page replays the scenarios only once the run has ended (finished, cancelled or failed), and shows the replay card and the report only then;
  - while the run goes, the progress list marks scenarios as run (grey dot), with no outcome, and the one running as current;
  - `followStepLog`, `drawStill` and the "step N so far" count are removed;
  - the replay card is titled "Each scenario, replayed from its step log".
- `testbed/remote_runs.py`: a remote run's "scenario" stage no longer carries a `live/` step-log address. The polling and the copy back a poll at a time are unchanged.

## Status
Built and reviewed; waiting for the user's review.
- Tests: full suite on `feat/55-results-after-run`: 808 passed, 4 skipped.
- Red first, with the page and `remote_runs.py` of 079a0ba:
  - the remote page test failed: a drawing was shown while the job ran (`assert (1 == 0)` on the drawing count), and later the run never reached the stage line the test waits for;
  - the three API tests failed on `'step_log' not in {... stage ...}`;
  - the local page test failed only on the new progress sentence.
  - A local run then reported its scenarios only when its whole batch had run (fixed since, see the end), so the old page drew nothing during a local run either. The lag the user saw came from remote runs.
  - The cancelled-run and failed-run tests pass on the old page too: it also replayed after the run had ended. They pin the decided behaviour.
  - The copying-back test from the code review was red before its fix.
- Code review (`code-review`), done:
  - Fixed: on a remote run, the progress list went back to "baseline", with nothing marked as run, once the stage became "copying back". It now remembers the furthest scenario stage, and marks every scenario as run while copying back. Test first (red, then green).
  - Fixed: after the run, the scenario being replayed is marked current again.
  - Updated: the screenshot names in tickets 44 and 46 and UI-CHECK.md, after the re-run.
  - Kept: the planted step-log test keeps its four parameters. They still show that no planted value reaches the page.
- Open item for the user (not new): a local run sends no stage events, and reports its scenarios only when the whole batch has run. So while it runs, the progress list keeps "baseline" as current, even when a later scenario is running. Before this ticket, the early drawing hid that. Fixing it needs a per-scenario progress event from the local runtime. Say if you want it as a ticket.
  - Fixed on 2026-12-24 at the user's word, as a small fix without a ticket of its own: a local run is judged and reported scenario by scenario, as each one ends. Docker and SSH runs still report theirs together.
  - `test_request_seam.py::test_a_local_run_tells_progress_of_each_run_as_it_ends_with_its_step_log_written`, and the local page test above now checks that the scenario marked current is the one that runs.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/59

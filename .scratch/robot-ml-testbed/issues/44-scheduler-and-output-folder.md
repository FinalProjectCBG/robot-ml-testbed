# 44: Run on a remote machine through its scheduler and output folder

**What to build:** Run a request whose model lives on a remote machine, where it is read in place rather than copied. When there's a scheduler, the run goes through Slurm; otherwise it starts directly over SSH. Each run writes to its own folder inside the output folder. The testbed polls that folder (the page shows the run's progress only while it goes, and its live view once it has ended: ticket 55). The report and step logs are copied back, and large files stay on the remote machine. The model is hashed inside the first job.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 45, 63–79, 86–88.

**Blocked by:** 40 (Model process), 41 (Environment process), 42 (Remote machines)

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`). Page-only parts were checked by hand in headless Chrome; the screenshots are in `reviews/ui-check/` (see `reviews/ui-check/UI-CHECK.md`).

- [ ] The model record holds a remote location (machine and path) and an output folder.
  - `test_remote_runs.py::test_a_remote_model_must_name_its_machine_output_folder_and_limits_correctly`
  - `test_remote_runs.py::test_a_machine_that_is_not_registered_is_refused_before_anything_runs`
  - `test_process_limits.py::test_a_model_on_this_computer_with_an_output_folder_is_refused_before_anything_runs`
- [ ] Each run writes to `<output folder>/<run-id>/`: the job's input without secrets, the step logs, stderr, the report and large files.
  - `test_remote_runs.py::test_each_run_writes_its_own_folder_and_secrets_reach_the_job_only_through_its_environment`
  - `test_remote_runs.py::test_the_report_and_step_logs_are_copied_back_and_large_files_stay_on_the_machine_listed_with_path_and_size`
- [ ] Secrets reach the job only through its environment.
  - `test_remote_runs.py::test_each_run_writes_its_own_folder_and_secrets_reach_the_job_only_through_its_environment`
  - `test_remote_security.py::test_a_secret_in_a_model_error_is_blanked_in_the_result_and_step_log_left_on_the_machine`
- [ ] Scheduler (Slurm):
  - [ ] the job is submitted with the recipe's resources and the job wall time;
    - `test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage`
    - `test_remote_security.py::test_a_job_wall_time_in_part_seconds_asks_slurm_for_the_next_whole_second`
  - [ ] status is checked;
    - `test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage`
    - `test_remote_security.py::test_one_squeue_blip_does_not_end_the_run_as_a_lost_job`
    - `test_remote_runs_review2.py::test_a_slurm_job_squeue_leaves_out_while_accounting_still_has_it_pending_is_followed_on`
    - `test_remote_runs_review3.py::test_a_status_file_saying_the_job_ended_while_it_still_runs_does_not_end_the_run`
  - [ ] **Cancel run** asks for confirmation, then cancels the job;
    - `test_remote_runs_ui.py::test_cancel_run_asks_for_confirmation_then_cancels_the_job`
    - `test_remote_runs.py::test_cancel_run_cancels_the_job_and_the_scenarios_not_run_are_errors`
    - `test_remote_runs.py::test_cancelling_a_run_with_no_scheduler_stops_its_model_process_too`
    - The page's confirm dialog was also seen in the browser (Part 2): `79-1-arm-queued-in-slurm.png`
  - [ ] a lost or killed job gives an error outcome with the reason.
    - `test_remote_runs.py::test_a_slurm_job_that_is_killed_ends_the_run_with_an_error_outcome_that_says_why`
    - `test_remote_runs.py::test_a_direct_job_that_is_killed_ends_the_run_with_an_error_outcome_that_says_why`
    - `test_remote_security.py::test_a_slurm_job_that_squeue_cannot_answer_for_again_and_again_is_given_up_and_cancelled`
    - `test_remote_security.py::test_contact_lost_for_three_polls_in_a_row_ends_the_run_saying_the_job_may_still_be_running`
    - `test_remote_runs_review3.py::test_a_slurm_job_slurm_no_longer_knows_is_said_without_calling_slurm_a_queue`
- [ ] A request on a machine with a scheduler is invalid without a job wall time.
  - `test_remote_runs.py::test_a_request_on_a_machine_with_a_scheduler_is_invalid_without_a_job_wall_time`
  - `test_remote_runs_ui.py::test_a_remote_request_without_a_job_wall_time_on_a_machine_with_a_scheduler_is_refused_when_proposed`
- [ ] The scheduler belongs to the remote machine and is not a runtime; the runtime stays SSH.
  - `test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage` (the scheduler comes from the machine's survey)
  - `test_remote_runs.py::test_with_no_scheduler_a_remote_model_runs_directly_over_ssh_and_gives_the_same_report_as_a_local_run` (`runtime == "ssh"`)
  - `test_remote_runs.py::test_without_a_scheduler_no_job_wall_time_is_needed_and_slurm_is_never_called`
  - `test_remote_machines.py::test_the_machine_entry_can_override_the_scheduler_the_survey_detected`
- [ ] Progress shows these stages: uploading, queued (the job number, and the wait if Slurm gives it), starting, scenario n of N, copying back.
  - `test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage`
  - `test_remote_runs_ui.py::test_the_progress_card_hears_each_stage_with_no_step_log_while_the_job_runs_and_the_live_view_reads_the_copy_back`
  - `test_remote_runs_review2.py::test_slurms_null_reason_is_not_shown_as_why_a_job_waits`
- [ ] The testbed polls the step logs every few seconds, never over an SSH connection held open. (Ticket 55 changed what the page does with them: while the job runs it shows the stages only; once the run has ended, each scenario is replayed from the step log copied back.)
  - `test_remote_security.py::test_a_run_is_followed_by_separate_short_ssh_calls_never_one_held_open`
  - `test_remote_runs_review2.py::test_without_a_poll_interval_the_run_folder_is_polled_every_few_seconds`
  - `test_remote_runs_ui.py::test_the_progress_card_hears_each_stage_with_no_step_log_while_the_job_runs_and_the_live_view_reads_the_copy_back`
  - `test_remote_runs_ui.py::test_a_remote_vla_or_planner_run_has_its_live_view_once_its_job_has_ended`
  - `test_page_in_chrome.py::test_during_a_remote_run_under_slurm_the_results_pane_shows_its_stages_only_then_the_results_once` (ticket 55: the page asks for no step log while the job runs)
  - The page following the job: checked by hand in the browser (story 79, as ticket 55 changed it): `79-2-arm-progress-only-while-job-runs.png`, `79-3-arm-progress-a-poll-later.png`, `79-4-arm-finished-replay-and-report.png`, `79-5-vla-progress-only-while-job-runs.png`, `79-6-vla-replay-after-the-run.png`, `79-5-planner-progress-only-while-job-runs.png`, `79-6-planner-replay-after-the-run.png`
- [ ] Copying back:
  - [ ] the report and step logs are copied back;
    - `test_remote_runs.py::test_the_report_and_step_logs_are_copied_back_and_large_files_stay_on_the_machine_listed_with_path_and_size`
    - `test_remote_runs_review2.py::test_a_step_log_over_a_mebibyte_is_copied_back_whole_in_polls_of_at_most_about_a_mebibyte`
    - `test_remote_runs_review3_gaps.py::test_a_job_that_fails_or_is_killed_has_its_step_log_copied_back_whole`
    - `test_remote_runs_review3.py::test_the_copy_back_of_the_step_logs_stops_at_what_they_held_when_the_job_ended`
  - [ ] large files are listed with their remote path and size, and a **Copy path** button;
    - `test_remote_runs.py::test_the_report_and_step_logs_are_copied_back_and_large_files_stay_on_the_machine_listed_with_path_and_size` (path and size)
    - The **Copy path** button: checked by hand in the browser (Part 2): `44-1-report-remote-files.png`, `44-2-copy-path-copied.png` (no automated test: page only)
  - [ ] the **Fetch** button goes through a command approval (43).
    - `test_remote_runs_ui.py::test_fetch_proposes_a_command_approval_and_only_running_it_once_copies_the_remote_file_here`
    - `test_remote_runs_ui.py::test_rejecting_a_fetch_is_not_told_to_the_agent`
    - `test_fetch_safety.py::test_a_fetch_runs_there_exactly_the_line_its_card_shows_inside_the_time_limit_of_a_fetch`
    - The button and its card: checked by hand in the browser (Part 2): `44-3-fetch-command-card.png`, `44-4-fetch-ran.png`
- [ ] Remote hashing:
  - [ ] the first job hashes the model, and the hash is cached, keyed by path, size and modification time;
    - `test_remote_runs.py::test_the_first_job_hashes_the_model_the_hash_is_cached_by_path_size_and_mtime_and_a_change_is_flagged`
    - `test_remote_security.py::test_a_hash_cached_before_inode_and_status_change_time_were_kept_counts_as_none`
  - [ ] until then the proposal shows a fingerprint;
    - `test_remote_runs_ui.py::test_the_proposal_shows_the_models_fingerprint_until_a_job_hashed_it_then_its_hash_and_flags_a_change`
    - `test_proposal_safety.py::test_a_model_not_hashed_yet_is_said_to_be_identified_by_every_part_of_its_fingerprint`
  - [ ] the report records the real hash;
    - `test_remote_runs_ui.py::test_the_proposal_shows_the_models_fingerprint_until_a_job_hashed_it_then_its_hash_and_flags_a_change`
    - `test_remote_runs.py::test_the_first_job_hashes_the_model_the_hash_is_cached_by_path_size_and_mtime_and_a_change_is_flagged`
  - [ ] a changed model is flagged as not verified.
    - `test_remote_runs.py::test_the_first_job_hashes_the_model_the_hash_is_cached_by_path_size_and_mtime_and_a_change_is_flagged`
    - `test_remote_security.py::test_a_model_whose_hash_is_not_the_one_the_proposal_showed_is_not_verified`
    - `test_remote_security.py::test_a_model_changed_without_changing_its_size_or_mtime_is_hashed_again`
- [ ] The same request gives the same report locally and remotely.
  - `test_remote_runs.py::test_with_no_scheduler_a_remote_model_runs_directly_over_ssh_and_gives_the_same_report_as_a_local_run`
  - `test_remote_runs.py::test_a_simulator_on_the_models_machine_starts_inside_the_job_and_gives_the_same_report_as_locally`
  - `test_model_types_as_processes.py::test_a_vla_or_planner_living_on_a_remote_machine_runs_there_with_its_simulator_and_gives_the_same_report`
- [ ] Tests at the request seam with fake `ssh`, `sbatch`, `squeue` and `scancel` that keep job state in files.
  - `tests/test_remote_runs.py` (the `remote` fixture: `FAKE_SSH` and `FAKE_SLURM`, job state in `slurm-state/<id>.json`), used by `test_remote_runs*.py`, `test_remote_security.py` and `test_remote_runs_ui.py`
  - `test_remote_runs_review3.py::test_the_fake_remotes_teardown_stops_a_process_detached_into_a_session_of_its_own`
- [ ] An optional real-machine test runs only when an environment variable names a registered remote machine.
  - `test_remote_runs.py::test_a_small_model_on_my_real_remote_machine_gives_the_same_report_as_locally` (skipped unless `ROBOT_TESTBED_REAL_MACHINE` is set; one of the 4 skips)

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. 21 criteria: all 21 have tests. In one of them the **Copy path** button itself is page only (its path and size are tested); it was checked by hand in the browser. The Fetch button and the live view following a job were also checked by hand.
- Changed by ticket 55 (2026-12-11, user request): the page no longer draws a remote run's scenarios from the step logs while the job runs. It shows the stages only, and replays each scenario once the run has ended, from the step logs copied back. The stage event no longer carries a `live/` step-log address. The polling of the run folder and the copy of the step logs a poll at a time stay: the report's step logs are made from them.
- Found in the hand check, fixed in 6dec85b: the waiting Fetch card showed a stray line reading `null` (the same cosmetic page bug as ticket 43), and on a remote run the progress list's current dot stayed on "baseline" (it now follows the stage line). Checked in headless Chrome by `test_page_in_chrome.py::test_a_waiting_fetch_card_shows_no_stray_null_line` and `::test_on_a_remote_run_the_scenario_marked_current_is_the_one_its_stage_line_names`. See reviews/ui-check/UI-CHECK.md, page bugs 1 and 2.
- Open items for the user:
  - Hostile-model sandbox (R3-01/R3-02): a model can overwrite its own result and status files in its run folder. The robustness side is fixed (a bad or forged file never crashes the run or leaves the job running); whether to sandbox the model (another user or a container) is your call. See reviews/round3/TRIAGE.md.
  - Early-stopped runs skip the final drain: a run that is cancelled, goes over its no-scheduler wall time or loses contact does not do the last copy-back of the step logs, so its logs are only as complete as the last poll (reviews/round3/SPEC.md, minor (a)).

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/54

# 40: Run the model under test as a model process

**What to build:** Let a model run as its own program started from a launch recipe, exchanging JSON lines with the testbed (ADR 0006). This runs locally, so no remote machine is needed yet. The existing control policy (`bc_policy`) moves behind this path as the first example, and it must give the same report as today.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 26–32, 36, 37, 39, 40, 42, 43, 47.

**Blocked by:** none

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`).

- [ ] The model record can hold a launch recipe for the model: setup lines, a start command and resources.
  - `test_model_process.py::test_the_launch_recipe_runs_its_setup_lines_before_the_start_command_and_is_kept_in_the_report`
  - `test_remote_runs.py::test_with_slurm_the_run_is_a_job_with_the_recipes_resources_and_wall_time_and_progress_names_each_stage` (resources)
- [ ] The protocol has these messages: `hello` (ready), `reset`, `observe` (observation in, action out) and `close`. There is one JSON object per line on stdin and stdout, and stderr is kept in the run folder.
  - `test_model_process.py::test_a_ready_model_process_answers_every_step_with_its_action`
  - `test_process_limits.py::test_each_model_process_is_sent_close_and_ends`
  - `test_model_process.py::test_what_a_model_process_prints_is_kept_in_the_run_folder_and_does_not_break_the_protocol`
  - `test_model_process.py::test_a_model_process_that_answers_with_something_other_than_a_json_line_gives_that_scenario_an_error`
- [ ] A Python wrapper means the user writes only `act(observation)`, and optionally `reset()`.
  - `test_model_process.py::test_a_ready_model_process_answers_every_step_with_its_action` (every tiny program in the file is only `act`/`reset` under `testbed/model_wrapper.py`)
  - `test_model_process.py::test_the_model_process_starts_once_for_the_scenarios_and_is_reset_between_them_and_the_baseline_has_its_own` (`reset()`)
- [ ] The process is started once per run and reset between scenarios. The baseline run gets its own process.
  - `test_model_process.py::test_the_model_process_starts_once_for_the_scenarios_and_is_reset_between_them_and_the_baseline_has_its_own`
- [ ] Start-up and step limits:
  - [ ] A request is invalid without them, and there are no defaults.
    - `test_model_process.py::test_a_model_process_without_its_start_up_and_step_limits_is_rejected_before_anything_runs`
    - `test_process_limits.py::test_a_model_process_with_an_unknown_time_limit_is_refused_before_anything_runs`
  - [ ] Going over the start-up limit stops the run before any scenario, with the end of stderr.
    - `test_model_process.py::test_a_model_process_slower_than_its_start_up_limit_stops_the_run_before_any_scenario`
    - `test_model_process.py::test_progress_carries_the_end_of_the_standard_error_of_a_model_process_that_never_became_ready`
  - [ ] Going over the step limit, or a crash, gives that scenario an error outcome, and a new process starts for the next scenario.
    - `test_model_process.py::test_a_model_process_over_its_step_limit_gives_that_scenario_an_error_and_a_new_process_runs_the_next`
    - `test_model_process.py::test_a_model_process_that_crashes_mid_run_gives_that_scenario_an_error_and_a_new_process_runs_the_next`
    - `test_process_limits.py::test_a_model_process_stopped_at_a_limit_is_stopped_with_everything_it_started`
- [ ] Nothing is retried on its own.
  - `test_model_process.py::test_a_model_process_that_fails_to_start_after_the_baseline_stops_the_run_and_nothing_is_retried`
- [ ] `bc_policy` run as a model process gives the same report as the in-process adapter.
  - `test_model_process.py::test_bc_policy_run_as_a_model_process_gives_the_same_report_as_the_in_process_adapter`
- [ ] Tests at the request seam, using tiny Python model programs: one that's ready, one that's slow to start, one that hangs, one that crashes mid-run, and one that prints to stderr.
  - ready: `test_model_process.py::test_a_ready_model_process_answers_every_step_with_its_action`
  - slow to start: `test_model_process.py::test_a_model_process_slower_than_its_start_up_limit_stops_the_run_before_any_scenario`
  - hangs: `test_model_process.py::test_a_model_process_over_its_step_limit_gives_that_scenario_an_error_and_a_new_process_runs_the_next`
  - crashes mid-run: `test_model_process.py::test_a_model_process_that_crashes_mid_run_gives_that_scenario_an_error_and_a_new_process_runs_the_next`
  - prints to stderr: `test_model_process.py::test_what_a_model_process_prints_is_kept_in_the_run_folder_and_does_not_break_the_protocol`

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. Every criterion above (10) has at least one test.
- Open items for the user: none of the three (hostile-model sandbox, "replaced" waiting commands, early-stopped runs skipping the final drain) belongs to this ticket.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/50

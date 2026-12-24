# 41: Run a user-launched simulator as an environment process

**What to build:** Let a simulator start from its own launch recipe and talk to the testbed in JSON lines, with the testbed always between it and the model (ADR 0006). Environment adapters then come in two kinds: built in, or an environment process.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 33–35, 37, 44.

**Blocked by:** 40 (Model process)

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`).

- [ ] The protocol has these messages:
  - [ ] `hello`, which declares the simulator's capabilities;
    - `test_environment_process.py::test_the_capability_check_uses_the_capabilities_the_environment_process_declares_in_its_hello`
    - `test_environment_process.py::test_a_simulator_whose_hello_does_not_declare_its_capabilities_never_becomes_ready`
  - [ ] `reset`;
    - `test_environment_process.py::test_the_mock_sim_copy_as_an_environment_process_runs_the_baseline_step_for_step_like_the_built_in_one`
    - `test_environment_process.py::test_the_mock_sim_copy_as_an_environment_process_gives_the_same_report_as_the_built_in_mock_sim` (each scenario starts from a reset scene)
  - [ ] `step`: an action goes in, and an observation, joint positions, task success and the instruction come out;
    - `test_environment_process.py::test_each_step_s_joint_positions_and_instruction_come_from_the_environment_process_through_the_testbed`
    - `test_model_types_as_processes.py::test_a_planner_on_an_end_effector_simulator_run_as_an_environment_process_meets_the_instruction_attacks` (task success: the control plan runs and passes)
  - [ ] `close`.
    - `test_process_limits.py::test_each_environment_process_is_sent_close_and_ends`
- [ ] The capability check between model types and environment adapters works for environment processes.
  - `test_environment_process.py::test_the_capability_check_uses_the_capabilities_the_environment_process_declares_in_its_hello`
  - `test_remote_runs.py::test_the_picker_uses_the_capabilities_the_remote_simulator_declares_in_its_hello_inside_the_job`
- [ ] Observation, instruction and execution attacks and faults still apply, because the testbed sits in the middle.
  - `test_environment_process.py::test_the_mock_sim_copy_as_an_environment_process_gives_the_same_report_as_the_built_in_mock_sim` (observation, model and execution faults)
  - `test_model_types_as_processes.py::test_a_vla_on_an_end_effector_simulator_run_as_an_environment_process_meets_the_camera_attacks_in_the_middle`
  - `test_model_types_as_processes.py::test_a_planner_on_an_end_effector_simulator_run_as_an_environment_process_meets_the_instruction_attacks`
  - `test_environment_process.py::test_a_scene_fault_is_left_out_on_an_environment_process_because_the_testbed_cannot_reach_inside_it` (the one kind that cannot apply is left out, with the reason)
- [ ] A copy of `mock_sim` run as an environment process gives the same report as the built-in one.
  - `test_environment_process.py::test_the_mock_sim_copy_as_an_environment_process_gives_the_same_report_as_the_built_in_mock_sim`
- [ ] Built-in `mock_sim` keeps working with no recipe.
  - `test_environment_process.py::test_the_built_in_mock_sim_runs_with_no_recipe_and_starts_no_environment_process`
- [ ] Limits:
  - [ ] The start-up limit covers the simulator too.
    - `test_environment_process.py::test_a_simulator_slower_than_its_start_up_limit_stops_the_run_before_any_scenario`
  - [ ] A scenario limit stops a scenario that never finishes, which gives an error outcome.
    - `test_environment_process.py::test_a_scenario_over_its_scenario_limit_is_stopped_with_an_error_outcome_and_the_next_one_still_runs`
    - `test_process_limits.py::test_an_environment_process_stuck_near_the_end_of_its_scenario_limit_is_stopped_at_that_limit_not_a_step_later`
  - [ ] A request is invalid without the scenario limit.
    - `test_environment_process.py::test_an_environment_process_without_its_limits_or_recipe_makes_the_request_invalid_before_anything_starts`
- [ ] Tests at the request seam, using tiny Python environment programs that are ready, slow to start, hang or crash.
  - ready: `test_environment_process.py::test_each_step_s_joint_positions_and_instruction_come_from_the_environment_process_through_the_testbed`
  - slow to start: `test_environment_process.py::test_a_simulator_slower_than_its_start_up_limit_stops_the_run_before_any_scenario`
  - hangs: `test_environment_process.py::test_a_simulator_over_its_step_limit_gives_that_scenario_an_error_and_a_new_process_runs_the_next`
  - crashes: `test_environment_process.py::test_a_simulator_that_crashes_mid_run_gives_that_scenario_an_error_and_a_new_process_runs_the_next`

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. Every criterion above (13) has at least one test.
- Open items for the user: none of the three (hostile-model sandbox, "replaced" waiting commands, early-stopped runs skipping the final drain) belongs to this ticket.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/51

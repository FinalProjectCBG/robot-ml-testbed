# 45: The run interview form

**What to build:** When the user says "run the testbed on X", the agent shows a form with only the fields the model record lacks. Each field is either filled in by the user or left to the agent, which fills it with a one-line reason. **Use these** saves the answers to the model record. The agent then writes the proposal, which picks scenarios from this model's earlier reports.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 46, 48–62.

**Blocked by:** 44 (Scheduler and output folder), 43 (Command approval)

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`).

- [ ] The form has these fields:
  - [ ] the remote machine, the model location and the output folder, each as a picker;
    - `test_run_interview.py::test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry`
    - `test_run_interview.py::test_a_model_on_this_computer_gets_the_run_interview_too_without_an_output_folder_or_job_wall_time`
  - [ ] the model and environment launch recipes, as editable text;
    - `test_run_interview.py::test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry`
    - `test_run_interview.py::test_the_environment_processs_time_limits_must_be_the_answers_too`
  - [ ] the four time limits;
    - `test_run_interview.py::test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry`
    - `test_run_interview.py::test_job_wall_time_is_asked_only_on_a_machine_with_a_scheduler`
    - `test_run_interview.py::test_the_environment_processs_time_limits_must_be_the_answers_too`
  - [ ] the limits;
    - `test_run_interview.py::test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry`
  - [ ] the scenarios.
    - `test_run_interview.py::test_asking_for_a_run_shows_a_form_with_every_field_the_model_record_lacks_and_pickers_from_the_registry`
- [ ] Each field can be ticked **Let the agent decide**. The agent's values come with reasons, for example the time limits it suggests.
  - `test_run_interview.py::test_fields_left_to_the_agent_come_back_with_a_reason_each_and_limits_left_to_it_are_the_reference_limits`
- [ ] The limits start from the environment's reference limits and are never guessed.
  - `test_run_interview.py::test_fields_left_to_the_agent_come_back_with_a_reason_each_and_limits_left_to_it_are_the_reference_limits`
  - `test_run_interview.py::test_limits_cannot_be_left_to_the_agent_where_there_are_no_reference_limits_to_start_from`
  - `test_run_interview.py::test_where_the_environment_states_no_reference_limits_the_limits_cannot_be_left_to_the_agent`
- [ ] **Use these** saves the answers to the model record, so the next run asks only what changed.
  - `test_run_interview.py::test_use_these_saves_the_answers_to_the_model_record_starts_nothing_and_the_agent_then_writes_the_proposal`
  - `test_run_interview.py::test_a_field_the_user_says_changed_is_asked_again_with_its_saved_answer_and_the_rest_are_kept`
  - `test_proposal_safety.py::test_a_secret_value_in_a_run_interview_answer_is_refused_and_never_saved_or_given_to_the_agent`
- [ ] Every value appears as exact text in the proposal.
  - `test_run_interview.py::test_a_proposal_that_changes_an_answer_is_refused_and_every_answer_appears_as_exact_text_in_the_proposal`
- [ ] Scenario choice:
  - [ ] it draws only on earlier reports with the same model hash;
    - `test_run_interview.py::test_a_model_that_changed_since_its_hash_was_cached_does_not_draw_on_the_old_hashs_reports`
    - `test_run_interview.py::test_a_model_not_hashed_yet_matches_no_earlier_report_so_every_scenario_counts_as_never_run`
  - [ ] it proposes, in this order: last time's failures, vulnerabilities never run on this model, narrow passes;
    - `test_run_interview.py::test_scenarios_left_to_the_agent_come_from_this_models_earlier_reports_failures_then_never_run_then_narrow_passes`
    - `test_run_interview.py::test_scenarios_left_to_the_agent_must_come_in_the_order_of_the_history_not_only_as_the_same_set`
  - [ ] clear passes are listed as skipped with the reason;
    - `test_run_interview.py::test_scenarios_left_to_the_agent_come_from_this_models_earlier_reports_failures_then_never_run_then_narrow_passes`
    - `test_run_interview.py::test_a_pass_whose_margin_is_exactly_the_narrow_margin_counts_as_a_clear_pass_and_is_skipped`
  - [ ] chat memory is never used.
    - `test_run_interview.py::test_scenarios_left_to_the_agent_never_draw_on_what_the_chat_said_about_earlier_runs`
- [ ] Tests at the chat UI's API with a scripted LLM and stored earlier reports.
  - `tests/test_run_interview.py` (all of it)

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. Every criterion above (14) has at least one test. (The form's drawing on the page was not part of the hand check; every field and answer is tested at the chat UI's API.)
- Open items for the user: none of the three (hostile-model sandbox, "replaced" waiting commands, early-stopped runs skipping the final drain) belongs to this ticket.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/55

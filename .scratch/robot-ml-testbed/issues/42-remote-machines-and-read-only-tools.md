# 42: Register remote machines; survey them and look inside them read-only

**What to build:** Register a remote machine by its `~/.ssh/config` host alias. Check whether it can be reached, run a machine survey, and give the chat agent read-only tools that work only inside model locations and output folders. Add a Machines panel to the chat UI.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 1–14.

**Blocked by:** none (it can be built alongside 40 and 41)

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`). Page-only parts were checked by hand in headless Chrome; the screenshots are in `reviews/ui-check/` (see `reviews/ui-check/UI-CHECK.md`).

- [ ] A remote machine entry, in the config file, holds:
  - [ ] a name and a host alias;
    - `test_remote_machines.py::test_a_registered_machine_shows_in_the_machines_panel_with_its_folders_and_as_connected`
    - `test_remote_machines.py::test_a_bad_machine_entry_in_the_config_file_is_rejected_with_the_reason`
    - `test_remote_machines.py::test_two_machines_cannot_share_a_name`
    - `test_remote_security.py::test_a_host_that_ssh_would_read_as_an_option_is_refused`
  - [ ] the Python to use;
    - `test_remote_machines.py::test_survey_again_reports_gpus_scheduler_container_tools_and_python_with_numpy`
    - `test_remote_machines.py::test_a_remote_python_without_numpy_is_reported_clearly`
  - [ ] an optional scheduler override;
    - `test_remote_machines.py::test_the_machine_entry_can_override_the_scheduler_the_survey_detected`
  - [ ] an optional `identity_secret`;
    - `test_remote_machines.py::test_ssh_uses_its_own_setup_and_an_identity_secret_reaches_only_ssh`
    - `test_remote_machines.py::test_an_identity_secret_that_is_not_a_key_is_a_refusal_the_agent_can_read`
  - [ ] parent folders allowed for discovery.
    - `test_remote_machines.py::test_a_registered_machine_shows_in_the_machines_panel_with_its_folders_and_as_connected`
    - `test_remote_machines.py::test_a_bad_machine_entry_in_the_config_file_is_rejected_with_the_reason` (a relative folder is refused)
- [ ] The testbed never reads key files or types passwords.
  - `test_remote_machines.py::test_each_machine_shows_as_connected_needing_a_login_with_the_ssh_command_or_unreachable` (`BatchMode=yes` on every ssh call)
  - `test_remote_machines.py::test_a_bad_machine_entry_in_the_config_file_is_rejected_with_the_reason` (a `password` field is refused)
  - `test_remote_folders_pinned.py::test_a_credential_folder_can_never_join_the_allowed_folders`
  - `test_proposal_safety.py::test_a_proposal_lists_the_folders_approving_adds_to_the_read_only_tools_and_refuses_home_root_and_ssh`
- [ ] The connection check uses batch-mode SSH and reports one of three states: connected, needs login (with the `ssh <name>` hint) or unreachable.
  - `test_remote_machines.py::test_each_machine_shows_as_connected_needing_a_login_with_the_ssh_command_or_unreachable`
- [ ] The machine survey reports GPUs, the scheduler (Slurm or none), container tools, and whether the remote Python has numpy. A missing numpy is reported clearly.
  - `test_remote_machines.py::test_survey_again_reports_gpus_scheduler_container_tools_and_python_with_numpy`
  - `test_remote_machines.py::test_a_plain_server_has_no_scheduler_and_no_gpus`
  - `test_remote_machines.py::test_a_remote_python_without_numpy_is_reported_clearly`
  - `test_remote_machines.py::test_surveying_a_machine_that_needs_a_login_says_so_and_an_unknown_one_is_not_found`
- [ ] The agent has four read-only tools: list a folder, find files by pattern, inspect a model file (without loading it), and run the survey.
  - `test_remote_machines.py::test_the_agent_gets_the_four_read_only_tools_for_the_registered_machines_and_their_folders`
  - `test_remote_machines.py::test_the_agent_lists_a_model_location_and_sees_the_listing_marked_as_untrusted_remote_data`
  - `test_remote_machines.py::test_the_agent_finds_files_by_pattern_without_following_symlinks_out_of_the_folder`
  - `test_remote_machines.py::test_the_agent_inspects_model_files_without_loading_them`
  - `test_remote_machines.py::test_the_agent_runs_the_machine_survey_and_the_panel_shows_it`
  - [ ] They refuse paths outside model locations, output folders and the listed parent folders, after resolving symlinks and `..`.
    - `test_remote_machines.py::test_listing_refuses_paths_outside_the_allowed_folders_after_resolving_symlinks_and_dots`
    - `test_remote_machines.py::test_inspecting_refuses_paths_outside_the_allowed_folders`
    - `test_remote_machines.py::test_the_agent_finds_files_by_pattern_without_following_symlinks_out_of_the_folder`
    - `test_remote_security.py::test_a_folder_swapped_for_a_symlink_after_its_check_never_shows_what_is_outside`
    - `test_remote_folders_pinned.py::test_a_remembered_folder_first_looked_in_and_then_swapped_is_not_looked_in`
    - `test_remote_folders_pinned.py::test_a_remembered_model_location_swapped_for_a_symlink_to_docker_credentials_is_not_looked_in`
- [ ] ~~In the chat, each tool call shows as a quiet, collapsible line with what it returned.~~ Replaced by ticket 53 (the user's decision, 2026-12-11): the page no longer draws tool lines or their raw data; the turn still carries each tool call's record over HTTP, and a machine the agent could not reach or that needs a login is told in a notice line.
  - `test_remote_machines.py::test_the_agent_lists_a_model_location_and_sees_the_listing_marked_as_untrusted_remote_data` (the `tools` record and its result in the turn)
  - On the page: see ticket 53; checked by hand in the browser (Part 2): `42-4-no-tool-line.png`, `42-5-unreachable-notice.png`
- [ ] A Machines panel opens from the header. It shows each machine's status, its last survey and its folders, with a **Survey again** button.
  - `test_remote_machines.py::test_a_registered_machine_shows_in_the_machines_panel_with_its_folders_and_as_connected` (the panel's data)
  - `test_remote_machines.py::test_the_agent_runs_the_machine_survey_and_the_panel_shows_it` (last survey)
  - `test_remote_machines.py::test_survey_again_reports_gpus_scheduler_container_tools_and_python_with_numpy` (the Survey again endpoint)
  - The header button, the panel and the **Survey again** button: checked by hand in the browser (Part 2): `42-1-header-machines-button.png`, `42-2-machines-panel-open.png`, `42-3-survey-again-result.png`
- [ ] Tests at the chat UI's API with a scripted LLM and the fake remote machine (fake `ssh`). They include escapes through symlinks and `..`.
  - `tests/test_remote_machines.py` (all of it), with `test_listing_refuses_paths_outside_the_allowed_folders_after_resolving_symlinks_and_dots` for the escapes

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. 13 criteria: all 13 have tests; for 2 of them (the tool line's drawing, the Machines panel and its button) the page part was also checked by hand. The tool line is no longer drawn since ticket 53.
- Open items for the user: none of the three (hostile-model sandbox, "replaced" waiting commands, early-stopped runs skipping the final drain) belongs to this ticket.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/52

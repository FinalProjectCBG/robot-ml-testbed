# 43: Command approval for the agent's shell commands

**What to build:** Let the agent propose a shell command for a remote machine. It runs once, only after the user approves its exact text on a command approval card (ADR 0005). A command approval never starts a run.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 15–25.

**Blocked by:** 42 (Remote machines)

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`). Page-only parts were checked by hand in headless Chrome; the screenshots are in `reviews/ui-check/` (see `reviews/ui-check/UI-CHECK.md`).

- [ ] The agent's command tool only proposes a command; the UI's approval endpoint runs it.
  - `test_command_approval.py::test_the_agents_command_is_only_proposed_and_shown_on_a_card_with_machine_command_and_reason`
  - `test_command_approval.py::test_run_once_runs_that_exact_text_once_on_that_machine_and_the_agent_gets_the_output_as_untrusted_data`
  - `test_command_approval.py::test_a_command_approval_never_starts_a_run_and_the_approval_gate_never_runs_a_command` ("a command approval never starts a run")
- [ ] One approval runs that exact text once, on that machine. An old, edited or replayed approval runs nothing.
  - `test_command_approval.py::test_run_once_runs_that_exact_text_once_on_that_machine_and_the_agent_gets_the_output_as_untrusted_data`
  - `test_command_approval.py::test_the_card_shows_the_exact_line_that_runs_there_inside_its_time_limit_and_the_approval_covers_it`
  - `test_command_approval.py::test_an_approval_for_an_edited_command_or_another_machine_runs_nothing`
  - `test_command_approval.py::test_a_replayed_approval_runs_nothing`
  - `test_command_approval.py::test_an_old_approval_runs_nothing_once_a_newer_command_replaced_it`
  - `test_command_safety.py::test_one_commands_approval_never_runs_the_same_text_proposed_for_another_machine`
- [ ] Commands have a time limit. Their output is capped in size, marked as untrusted data and has secrets blanked before the agent sees it.
  - `test_command_approval.py::test_a_command_is_stopped_at_its_time_limit`
  - `test_command_approval.py::test_a_command_the_remote_time_limit_stops_first_is_reported_as_stopped_at_its_time_limit`
  - `test_command_approval.py::test_a_command_that_exits_124_by_itself_before_its_time_limit_is_not_reported_as_stopped`
  - `test_command_safety.py::test_an_approved_command_stopped_at_its_time_limit_is_stopped_on_the_machine_too`
  - `test_command_safety.py::test_an_approved_command_is_stopped_on_the_machine_when_ssh_hangs_up_before_its_remote_time_limit`
  - `test_command_approval.py::test_a_commands_output_is_capped_in_size`
  - `test_command_approval.py::test_run_once_runs_that_exact_text_once_on_that_machine_and_the_agent_gets_the_output_as_untrusted_data` (untrusted marking)
  - `test_command_approval.py::test_secret_values_in_a_commands_output_are_blanked_before_the_agent_or_the_page_sees_them`
  - `test_command_approval.py::test_a_secret_cut_by_the_start_of_the_output_shows_no_part_of_its_value`
  - `test_command_safety.py::test_a_secret_cut_by_the_end_of_the_captured_output_shows_no_part_of_its_value`
- [ ] A command that contains a known secret's value is refused.
  - `test_command_approval.py::test_a_command_that_contains_a_secret_value_is_refused_when_proposed`
  - `test_command_safety.py::test_a_secret_exactly_as_long_as_the_shortest_blanked_value_is_refused_in_a_command`
- [ ] The card:
  - [ ] is small and clearly different from the proposal card;
    - Checked by hand in the browser (Part 2): `43-1b-command-card-closeup.png`, `43-5-command-cards-beside-proposal-card.png` (no automated test: page only)
  - [ ] shows a tag with the machine, the exact command and the agent's reason;
    - `test_command_approval.py::test_the_agents_command_is_only_proposed_and_shown_on_a_card_with_machine_command_and_reason`
    - `test_command_approval.py::test_the_card_shows_the_exact_line_that_runs_there_inside_its_time_limit_and_the_approval_covers_it` (the "Runs there exactly as" line)
    - `test_command_safety.py::test_a_secret_value_in_the_agents_reason_is_blanked_on_the_card`
    - Drawing checked by hand in the browser (Part 2): `43-1-command-card-waiting.png`, `43-1b-command-card-closeup.png`
  - [ ] shows a ⚠ line when the command touches anything outside the user's folders;
    - `test_command_approval.py::test_the_card_warns_when_a_command_touches_paths_outside_the_users_folders`
    - Drawing checked by hand in the browser (Part 2): `43-3-command-card-outside-warning.png`
  - [ ] has **Run once** and **Reject** buttons;
    - The endpoints behind them: `test_command_approval.py::test_run_once_runs_that_exact_text_once_on_that_machine_and_the_agent_gets_the_output_as_untrusted_data`, `test_command_approval.py::test_a_rejected_command_never_runs_and_the_agent_is_told_with_the_next_message`, `test_command_safety.py::test_a_command_that_ran_cannot_be_rejected_after`
    - The buttons: checked by hand in the browser (Part 2): `43-1-command-card-waiting.png`, `43-2-command-card-ran-collapsed.png`, `43-4-command-card-rejected.png`
  - [ ] collapses to the command and the start of the output once it has run.
    - `test_command_approval.py::test_run_once_runs_that_exact_text_once_on_that_machine_and_the_agent_gets_the_output_as_untrusted_data` (`output_start` in the answer)
    - The collapsing: checked by hand in the browser (Part 2): `43-2-command-card-ran-collapsed.png`, `43-2b-ran-closeup.png`
- [ ] Approval text in the agent's reply has no effect, as with the approval gate's tests.
  - `test_command_approval.py::test_approval_text_from_the_agent_runs_no_command`
  - `test_command_approval.py::test_a_command_approval_never_starts_a_run_and_the_approval_gate_never_runs_a_command`
- [ ] Tests at the chat UI's API with a scripted LLM and the fake remote machine.
  - `tests/test_command_approval.py` and `tests/test_command_safety.py` (all of them)

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. 11 criteria: 10 have tests; 1 ("small and clearly different from the proposal card") is page only and was checked by hand in the browser. The buttons and the collapsing were also checked by hand.
- Found in the hand check, fixed in 6dec85b: a stray line reading `null` on a waiting card without a ⚠ warning and on a ran card with short output (cosmetic). The page now leaves empty parts out; checked in headless Chrome by `test_page_in_chrome.py::test_a_waiting_command_card_without_a_warning_and_its_ran_card_show_no_stray_null_line`. See reviews/ui-check/UI-CHECK.md, page bug 1.
- Changed by ticket 57 (2026-12-24, [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D1): the card no longer keeps the exact wrapped line in sight ("Runs there exactly as", decision B04). It shows the agent's exact command and the time limit in plain words, and folds the full line behind "Show exactly what runs", before the command runs and after. The approval still covers the full line. ADR 0005 says the same. Settled by Dekel; spec 32 (Q1) asks shshalom to approve it.
- Open items for the user:
  - "Replaced" waiting commands: a new command marks every older waiting one "replaced" (it can no longer run). The spec only says an old or edited command runs nothing. Keep this, or let several commands wait at once? (reviews/round3/TRIAGE.md, from round 2)

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/53

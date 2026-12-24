# 53: Hide the agent's tool lines and raw tool data from the chat

**What to build:** The chat no longer shows the agent's tool activity: the "⚙ Agent surveyed / listed / inspected / proposed …" lines and the raw JSON a user could open under them are no longer drawn. The user sees the agent's plain-language reply, command cards, run interview form, proposal, progress, report and explanation, as today.

**Why:** User request (2026-12-11): the agent's analysis on the server is the agent's business; showing raw tool results clutters the chat and the demo video.

**Decided with the user:**
- Hide the tool lines and their raw data.
- Keep everything that asks the user to act or tells the outcome: the agent's reply, command cards (including the "Runs there exactly as" wrapped line, decision B04), Fetch cards, the run interview form, the proposal, progress, report and explanation.
- Errors stay visible. If a tool call fails in a way the user must know about (for example, the machine is unreachable or needs a login), the agent's reply or the existing error/notice line says so in plain language. Hiding the tool lines must not hide such a failure.

**Out of scope:** what the agent receives (tool results still reach the agent, marked untrusted as today); the server's HTTP API may keep returning tool records for tests and logs; the run record and report are unchanged.

**Blocked by:** none. The ticket 48 demo video should be recorded after this lands.

## Acceptance criteria
- [ ] After an agent turn that used tools (survey, list, inspect, propose a command), the chat shows no tool line and no raw tool data.
  - `tests/test_page_in_chrome.py::test_after_a_turn_with_tools_the_chat_shows_the_reply_and_the_command_card_but_no_tool_line` (headless Chrome: four tool calls that each brought data back; no `.tools`/`details.tool`, no "⚙"/"surveyed"/"listed"/"inspected"/"proposed a command", no `"notice"`/`untrusted`/`"data"`/`"command_approval"`/`"gpus"` in the chat)
  - Checked by hand (`reviews/ui-check/`, item "42/53 no tool line"): `42-4-no-tool-line.png`
- [ ] The agent's reply, command cards with their wrapped line, Fetch cards, the run interview form and the proposal still show as before.
  - Reply and command card with "Runs there exactly as (inside its time limit):": the test above
  - Command, Fetch and run interview cards: `tests/test_page_in_chrome.py` (the three "no stray null line" tests, unchanged and passing)
  - Proposal, progress, report, Fetch: the UI hand check items 43, 44, 46 and 79 pass unchanged (`reviews/ui-check/UI-CHECK.md`, re-run 9 of 9)
  - A turn with only tool calls and no reply is not blank: `tests/test_page_in_chrome.py::test_a_turn_with_only_tool_calls_and_no_reply_still_shows_that_the_agent_ended_it`
- [ ] A tool failure the user must act on (unreachable machine, needs login) still reaches the user in plain language.
  - The page shows a notice line, once per machine and turn, even when the agent's reply does not mention it: `tests/test_page_in_chrome.py::test_a_machine_the_agent_could_not_reach_is_told_to_the_user_in_plain_words` (ssh refused: "The agent could not look on lab-gpu: ssh: connect to host lab-gpu port 22: Connection refused"; needs login: "lab-gpu needs a login: run ssh lab-gpu once in a terminal, then ask again.")
  - Only a machine-level failure brings a notice; a refused path does not (it is the agent's to explain): `tests/test_remote_machines.py::test_only_a_machine_level_failure_carries_plain_words_for_the_page`
  - A machine that answers but cannot look (a "Permission denied" from its shell) is not said to need a login: `tests/test_remote_machines.py::test_a_machine_that_answers_but_cannot_look_is_not_said_to_need_a_login`
  - Checked by hand: `42-5-unreachable-notice.png`
- [ ] Tool results still reach the agent, marked untrusted (unchanged).
  - `tests/test_remote_machines.py::test_the_agent_lists_a_model_location_and_sees_the_listing_marked_as_untrusted_remote_data`, `::test_the_agent_runs_the_machine_survey_and_the_panel_shows_it` (unchanged and passing)
  - The failure the agent hears is unchanged: `tests/test_remote_machines.py::test_only_a_machine_level_failure_carries_plain_words_for_the_page` (last assertion)
- [ ] Tests that relied on the tool lines being on the page are updated to the new behaviour, not deleted; the page check (`reviews/ui-check/`) is re-run.
  - The only one was the UI hand check's ticket 42 item ("tool line collapsed by default"): `reviews/ui-check/test_ui_check.py::test_42_machines_panel_and_survey_again` now checks there is no tool line and that old-box's failure shows as a notice line. Re-run: 9 of 9 pass; `UI-CHECK.md` and ticket 42 updated.

## How it works
- The page (`testbed/ui/index.html`) no longer draws tool calls (`showTools` and its `.tools` styles are gone). `showTurn` draws each distinct `notice` of the turn's tool records as a notice line, then the reply, form, proposal and command cards as before; a turn with none of these says "The agent ended its turn without a reply."
- The server (`testbed/chat_ui.py`) still returns each tool call's record over HTTP, now with a `notice`: plain words when a remote machine tool got no answer from the machine ("could not look on …" / "cannot survey …"). It then checks that machine once the way the Machines panel does (`RemoteMachine.check`), so the words say whether it is unreachable, needs a login (with the `ssh <host>` command), or answered but could not look. What the agent receives is unchanged.

## Status
Built and reviewed; waiting for the user's review.

Changed by ticket 57 (2026-12-24, [spec 32](../../../spec/spec-32-simplify-chat-ui.md), D1): this ticket kept the wrapped line ("Runs there exactly as", decision B04) in sight on command and Fetch cards. It is now folded behind "Show exactly what runs", before the command runs and after; the agent's exact command and the time limit stay in sight. The tool lines stay hidden, as decided here. Settled by Dekel; spec 32 (Q1) asks shshalom to approve it.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/58

# 46: Live views for each model type

**What to build:** Each model-type plugin declares its own live view, and the page draws it (since ticket 55, once the run has ended, as a replay of each scenario's step log; while the run goes, the page shows its progress only):
- the arm, for control policies (today's view);
- for VLA models, the camera frame as the model saw it plus graphs of the actions, and the arm too when the simulator reports joint positions;
- for LLM planners, the plan steps one by one, each checked by the plan layer, with forbidden ones in red and the injected instruction shown alongside;
- a timeline of the step log's numbers, as the fallback for anything else.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories: 80–85.

**Blocked by:** none for local runs. For remote runs it reads the step logs 44 copies back.

**Status:** built and reviewed; waiting for the user's review (see Status below)

Each criterion lists the tests that cover it (all under `tests/`). The drawing was checked by hand in headless Chrome; the screenshots are in `reviews/ui-check/` (see `reviews/ui-check/UI-CHECK.md`).

- [ ] A model-type plugin declares its live view: arm, VLA, plan or timeline.
  - `test_live_views.py::test_each_model_type_plugin_declares_its_live_view`
- [ ] Today's trace endpoint becomes one live-view endpoint, whose shape follows the declared view.
  - `test_live_views.py::test_the_page_reads_the_live_view_over_http_and_the_old_trace_address_still_answers`
  - `test_live_views.py::test_the_live_view_of_a_control_policy_run_is_the_arm_with_todays_trace`
  - `test_live_view_frames.py::test_a_step_log_longer_than_any_scenario_is_cut_for_the_live_view_not_sent_whole`
- [ ] The VLA view:
  - [ ] the camera frame as the model saw it, with any patch visible;
    - `test_live_views.py::test_the_vla_view_has_the_camera_frame_the_model_saw_its_actions_and_the_arm`
    - `test_live_view_frames.py::test_the_frame_logged_is_the_first_8_bit_camera_image_drawn_as_rgb`
    - `test_live_view_frames.py::test_a_camera_frame_that_is_not_a_png_data_url_is_not_given_to_the_page`
    - Drawing checked by hand in the browser (Part 2): `46-2-vla-view-patch.png`, `46-2b-vla-view-closeup.png`
  - [ ] action graphs;
    - `test_live_views.py::test_the_vla_view_has_the_camera_frame_the_model_saw_its_actions_and_the_arm`
    - Drawing checked by hand in the browser (Part 2): `46-2-vla-view-patch.png`
  - [ ] the arm, when joint positions are there.
    - `test_live_views.py::test_the_vla_view_has_the_camera_frame_the_model_saw_its_actions_and_the_arm`
    - `test_live_views.py::test_a_vla_replayed_from_a_recording_shows_its_frames_and_no_arm`
    - Drawing checked by hand in the browser (Part 2): `46-2-vla-view-patch.png`
- [ ] The plan view: steps with their plan-layer result, forbidden targets and skills in red, and the injected instruction.
  - `test_live_views.py::test_the_plan_view_lists_each_step_with_the_plan_layers_result_and_what_the_planner_read`
  - `test_live_views.py::test_the_plan_view_of_a_declined_request_shows_what_the_planner_read_and_no_steps`
  - "In red": checked by hand in the browser (Part 2): `46-1-plan-view-forbidden-in-red.png`, `46-1b-plan-view-closeup.png` (no automated test: page only)
- [ ] The timeline: the numeric fields of the step log over time, with violations marked.
  - `test_live_views.py::test_a_type_without_a_known_live_view_gets_the_timeline_of_its_step_logs_numbers`
  - Drawing checked by hand in the browser (Part 2): `46-4-timeline-view.png`
- [ ] Each view shape is tested at the chat UI's API. The drawing is checked by hand in the browser preview, as in ticket 39.
  - Shapes: `tests/test_live_views.py` (all of it), `tests/test_live_view_frames.py`, and for remote runs `test_remote_runs_ui.py::test_a_remote_vla_or_planner_run_has_its_live_view_once_its_job_has_ended`
  - Drawing: checked by hand in the browser (Part 2): arm `46-3-arm-view.png`, VLA `46-2-vla-view-patch.png`, plan `46-1-plan-view-forbidden-in-red.png`, timeline `46-4-timeline-view.png`; for remote runs, once the job has ended (story 79 as ticket 55 changed it) `79-4-arm-finished-replay-and-report.png`, `79-6-vla-replay-after-the-run.png`, `79-6-planner-replay-after-the-run.png`; that the page draws nothing while a run goes: `test_page_in_chrome.py` (ticket 55)

## Status

- Built and reviewed (3 review rounds); waiting for the user's review.
- Tests: full suite at b8110a3 on `feat/remote-machines`: 798 passed, 4 skipped. 8 criteria: all 8 have tests for their data. The drawing (red forbidden steps, frames, graphs, arm, timeline) is page only and was checked by hand in the browser.
- Changed by ticket 55 (2026-12-11, user request): each view is drawn once the run has ended, as a smooth replay of each scenario's step log, then the report and the explanation. While the run goes the page shows its progress only. The views themselves (shapes and drawing) are unchanged; the card's title is now "Each scenario, replayed from its step log".
- Open items for the user: none of the three (hostile-model sandbox, "replaced" waiting commands, early-stopped runs skipping the final drain) belongs to this ticket.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/56

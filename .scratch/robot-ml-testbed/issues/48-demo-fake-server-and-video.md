# 48: A Docker fake server and a recorded remote-machine demo video

**What to build:** A local Docker container that behaves like a real remote machine, and a recorded video of the whole flow against it.

The container has:
- a real SSH server;
- its own Python with numpy;
- fake Slurm commands: `sbatch`, `squeue`, `scancel` and `sacct`.

The video shows:
1. opening the chat UI;
2. the Machines panel showing the fake server as connected;
3. the agent surveying it and finding the YOLO model (ticket 47) in its model folder;
4. the run interview form;
5. the proposal and **Approve**;
6. the job queued in "Slurm";
7. the live VLA view of the frames YOLO saw, with the camera attacks;
8. the report copied back;
9. the agent's explanation.

**Blocked by:** 47.

**Status:** built and reviewed; waiting for the user's review (see Status below)

**Approved downloads (user, 2026-12-10):** the `python:3.11-slim` base image (about 50 MB). The YOLO downloads are covered by ticket 47.

**Agreed changes (user, 2026-12-11), which replace parts of the list above:** the base image is the local
`python:3.12-slim-bookworm` (no other download; apt packages inside the build only); the model on the fake server is a
stand-in VLA chosen by config (`config/fake-server-demo.json`), so ticket 47's YOLO model is a config change later;
the agent is the labelled scripted demo agent (no LLM, no API key); the key and ssh config live in
`~/.config/robot-ml-testbed/fake-server/`, never `~/.ssh`. The video shows: connecting to the machine, the survey, a
look at an allowed folder, a command card run once, a proposal approved, a run through the fake Slurm, the live view,
the report, and a Fetch.

**Later changes (user, 2026-12-11), which replace the scripted agent for the video:**
- The video's agent is a live LLM: Claude Haiku through the local `claude` CLI (backend "claude-cli",
  `config/agent-llm.claude-cli.json`), on the user's own Claude login, with no API key. The scripted remote demo agent
  stays for the tests and as a fallback flow. This uses the user's own Claude plan, which suits a demo; a real product
  should switch to an API backend with its own key (`anthropic` in `config/agent-llm.json`), a change to the LLM config
  only.
- The video shows the connecting step itself: bgu-cluster unreachable in the Machines panel, then Check connection
  (with the ssh command it runs) and connected, about 3 s on each state.
- The machine is named "bgu-cluster" everywhere the viewer sees it: it is the fake server standing in for the BGU
  cluster. The container, its label, the image and the key folder keep their names.
- The chat's tool lines (ticket 53) and the live drawings during a run (ticket 55) are changed on other branches; the
  final video is recorded after both are merged.

Each criterion lists the tests that cover it (all in `tests/test_fake_server.py` unless named otherwise).

- [ ] A Dockerfile and a script to start and stop the fake server (`docker/fake-server/`, `scripts/fake_server.py`):
  - `test_start_builds_the_image_from_the_local_base_when_it_is_not_there_yet`
  - `test_stop_removes_only_the_container_this_script_started`, `test_stop_leaves_a_container_of_that_name_it_did_not_start`
  - `test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm` (real Docker; skipped without Docker or the built image)
  - [ ] it listens on localhost only;
    - `test_start_publishes_ssh_on_localhost_only_and_copies_in_the_servers_own_keys`
    - `test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm` (`docker port` says 127.0.0.1 only)
  - [ ] it uses an SSH key made only for it, kept outside the repository, with a `~/.ssh/config`-style host entry the testbed reads through its own config.
    - Kept in `~/.config/robot-ml-testbed/fake-server/`, never `~/.ssh`: `test_the_key_folder_is_under_the_testbeds_own_config_folder_never_ssh`, `test_a_key_folder_in_or_holding_ssh_is_refused`, `test_a_key_folder_that_leads_into_ssh_through_a_symlink_is_refused`
    - The keys, ssh config, pinned host key and machine entry: `test_prepare_writes_the_servers_own_keys_ssh_config_known_host_and_machine_entry_into_its_folder_only`, `test_prepare_again_keeps_the_keys_and_follows_a_new_port`, `test_on_port_22_the_known_host_is_written_without_a_port`
    - The machine entry's own ssh config (`ssh_config`, given to ssh as `-F`): `test_a_machine_entry_with_its_own_ssh_config_file_gives_ssh_that_file`, `test_a_machine_entry_without_an_ssh_config_file_leaves_ssh_its_own`, `test_an_ssh_config_that_is_not_an_absolute_path_is_refused`, `test_the_needs_login_hint_of_a_machine_with_its_own_ssh_config_names_that_file`
- [ ] The container has a real SSH server, its own Python with numpy, and fake `sbatch`, `squeue`, `scancel` and `sacct`.
  - Real container: `test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm`
  - The fake Slurm (run here): `test_a_job_waits_in_the_fake_slurm_runs_where_sbatch_says_and_ends_completed`, `test_sbatch_without_parsable_says_submitted_batch_job_and_each_job_has_its_own_number`, `test_the_job_inherits_the_environment_sbatch_was_given`, `test_a_failing_job_ends_failed_with_its_exit_code`, `test_scancel_stops_a_running_job_and_all_it_started`, `test_a_job_past_its_wall_time_is_stopped_and_ends_timeout`, `test_the_commands_work_by_the_names_they_are_linked_as_in_the_image`, `test_a_job_whose_keeper_cannot_start_it_ends_failed_instead_of_waiting_forever`, `test_a_cancelled_job_stays_cancelled_once_its_script_ends`
- [ ] A remote-machines config entry for it, with its model folder and output folder.
  - The entry (`remote-machines.json` in the key folder, folder `/home/tester/models`): `test_prepare_writes_the_servers_own_keys_ssh_config_known_host_and_machine_entry_into_its_folder_only`
  - The model's location, output folder (`/home/tester/runs`) and launch recipes: `config/fake-server-demo.json`; `test_the_stand_in_vla_puts_the_bowl_on_the_plate_and_fails_under_camera_noise_in_the_stand_in_scene`
- [ ] The run goes through the real SSH path: the code is uploaded; the job is submitted to the fake Slurm; the page shows its progress (queued, the stage lines) while it runs; the results are copied back and shown once, with the replay, after it ends (ticket 55).
  - Fake ssh with the image's fake Slurm: `test_the_testbed_runs_a_remote_request_through_the_fake_slurm_of_the_image`, `test_the_scripted_remote_demo_surveys_looks_asks_a_command_interviews_proposes_runs_through_slurm_and_fetches`
  - Real ssh into the container: the recorded video (below); the survey and a Slurm job also in `test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm`
- [ ] `scripts/record_demo.py` gains a remote-machine flow. The video is converted to MP4 with `scripts/to_mp4.py`.
  - `test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page` (headless Chrome, every step in order; while the job runs, a "Scenario N of M" stage line and no drawing or report; the replay and report after)
  - `test_the_remote_flow_says_to_start_the_fake_server_when_its_machine_entry_is_not_there`, `test_the_remote_flow_refuses_an_agent_that_does_not_play_the_remote_demo`
  - MP4: made by `record_remote` through `scripts/to_mp4.py`; the recorded video (below)
- [ ] The demo uses a live LLM if one is set up, or the labelled scripted demo agent if not.
  - Live: Claude Haiku through the local `claude` CLI, `tests/test_claude_cli.py` (a fake `claude` on PATH; no real
    call in the suite): a plain answer, a tool call, tool calls in the `<function_calls>` form, the conversation and
    tool results sent back, a timeout, a non-zero exit, output that is not a JSON result, a missing CLI, no secret or
    testbed variable in the child's environment, the CLI's flags (print mode; no tools, MCP servers, settings, skills or
    saved session; an empty temporary folder), the config file; `test_the_remote_flow_takes_a_live_llm_and_gives_it_one_clear_request_per_step_on_bgu_cluster`
  - Agreed: the scripted remote demo agent only (`config/agent-llm.scripted-remote-demo.json`). `test_the_remote_demo_agent_is_labelled_scripted_and_reads_the_demo_config_named_in_its_llm_config`, `test_the_remote_demo_agent_starts_again_when_asked_after_a_rejected_command`, `test_the_remote_demo_agent_proposes_nothing_for_a_model_on_this_computer`, `test_the_remote_demo_explanation_names_an_error_apart_from_the_weak_spots`
- [ ] The video shows each agreed step, in order.
  - The connecting step: `test_check_connection_checks_one_machine_again_over_ssh_and_says_what_it_ran`,
    `test_check_connection_of_an_unknown_machine_is_not_found` (`tests/test_remote_machines.py`), and the
    "not connected" then "connected" steps of `test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page`
  - The name bgu-cluster: `test_the_fake_server_is_named_bgu_cluster_for_the_viewer_and_keeps_its_container_name`
  - `test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page`; frames of the real recording checked by eye (below)
- [ ] `docs/demo-script.md` explains how to run it (path C).
  - Not tested: a document.

## Status

- Built and reviewed (two code-review rounds; their findings are fixed, see the report); waiting for the user's
  review. Not done until the user says so.
- The video (not in git; `demo/` is excluded): `demo/48/demo-20261211-160219.mp4`, with its .webm. It was recorded with
  the live agent, **Claude Haiku** through the `claude` CLI, after tickets 53 and 55 were merged (H.264, 1440 x 812,
  25 fps, 8919 frames, about 5 min 57 s). Key frames: `demo/48/live-frames/01-bgu-cluster-unreachable.png` to
  `11-fetch.png`.
  - Checked by eye at 23 points:
    - bgu-cluster unreachable ("Connection refused"), then connected;
    - Haiku's survey reply (Slurm, no GPUs, `/usr/bin/python3` 3.11.2 with numpy 1.24.2);
    - the folder with `stand-in-vla`;
    - command card C1 run once;
    - the run interview, then proposal P1 approved;
    - "Queued on bgu-cluster as Slurm job 1001";
    - while the job runs, the progress only ("Scenario 4 of 5: adversarial-patch"; no drawing, no results);
    - after it, the replay, the report and Haiku's explanation, once. Baseline and stale-frames pass;
      camera-noise, adversarial-image and adversarial-patch fail; resilience index 0.25;
    - a Fetch of `02-baseline.stderr.log` (67 bytes).
    - No tool lines in the chat.
  - The take made 16 real CLI calls. The chat waits about 100 s while Haiku writes the proposal: the testbed refuses
    its first drafts and the agent's own loop corrects them. The video keeps that wait as it happened.
  - Takes in all, four:
    - a test take, stopped before it finished;
    - a test take that went through the whole flow;
    - a take where Haiku answered the survey with an unreadable `<call>` block (the backend now reads that form too);
    - this one.
  - The earlier scripted video, `demo/48/demo-20261211-141639.mp4`, stays as the scripted take.
- Tests: `tests/test_claude_cli.py` (a fake `claude` on PATH; the suite never calls the real CLI), and
  `tests/test_fake_server.py` and `tests/test_remote_machines.py` for the connection check, the rename and the record
  flow. Full suite with `DOCKER_HOST=unix:///nonexistent/docker.sock`, after merging `feat/remote-machines` (5122e6c): 892 passed, 5 skipped.
- Agreed changes from the ticket text: no YOLO (ticket 47 not done yet; the model is the config entry `model` of
  `config/fake-server-demo.json`), the local `python:3.12-slim-bookworm` base image (not 3.11-slim). The run
  interview's launch recipes and limits are seeded into a fresh model record per take from the demo config, so the
  form asks only the machine, the folders, the time limits and the scenarios.
- New: a remote machine entry may name its own ssh config file (`ssh_config`, given to ssh as `-F`); the needs-login
  hint then names it too. Each machine card has Check connection.
- The claude-cli backend uses the user's own Claude plan, which suits a demo on one machine; a real product should
  switch to an API backend with its own key (`anthropic`, `config/agent-llm.json`), a change to the LLM config only.

### Re-run the demo

```bash
python scripts/fake_server.py start      # the first time only: builds the image (apt only) and the key folder
python scripts/record_demo.py --flow remote --llm-config config/agent-llm.claude-cli.json --out demo/48
python scripts/fake_server.py stop       # the image and ~/.config/robot-ml-testbed/fake-server stay
```

The recording stops the fake server and starts it again on camera (on the port it was last started on), so the video
shows bgu-cluster connect; `--no-connect-on-camera` leaves it as it is. Without `--llm-config` it uses the scripted
remote demo agent. With real Docker: if your shell sets `DOCKER_HOST` to something else (the test suite uses
`unix:///nonexistent/docker.sock`), unset it for these commands. The SSH port is 2232 on 127.0.0.1 (`--port` to change).

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/57

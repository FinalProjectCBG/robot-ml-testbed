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
- [ ] The run goes through the real SSH path: the code is uploaded; the job is submitted to the fake Slurm; the live view is polled; the results are copied back.
  - Fake ssh with the image's fake Slurm: `test_the_testbed_runs_a_remote_request_through_the_fake_slurm_of_the_image`, `test_the_scripted_remote_demo_surveys_looks_asks_a_command_interviews_proposes_runs_through_slurm_and_fetches`
  - Real ssh into the container: the recorded video (below); the survey and a Slurm job also in `test_the_fake_server_in_docker_is_surveyed_over_real_ssh_and_runs_a_job_through_its_slurm`
- [ ] `scripts/record_demo.py` gains a remote-machine flow. The video is converted to MP4 with `scripts/to_mp4.py`.
  - `test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page` (headless Chrome, every step in order)
  - `test_the_remote_flow_says_to_start_the_fake_server_when_its_machine_entry_is_not_there`, `test_the_remote_flow_refuses_an_agent_that_does_not_play_the_remote_demo`
  - MP4: made by `record_remote` through `scripts/to_mp4.py`; the recorded video (below)
- [ ] The demo uses a live LLM if one is set up, or the labelled scripted demo agent if not.
  - Agreed: the scripted remote demo agent only (`config/agent-llm.scripted-remote-demo.json`). `test_the_remote_demo_agent_is_labelled_scripted_and_reads_the_demo_config_named_in_its_llm_config`, `test_the_remote_demo_agent_starts_again_when_asked_after_a_rejected_command`, `test_the_remote_demo_agent_proposes_nothing_for_a_model_on_this_computer`, `test_the_remote_demo_explanation_names_an_error_apart_from_the_weak_spots`
- [ ] The video shows each agreed step, in order.
  - `test_the_recorded_remote_flow_goes_through_every_step_of_the_demo_on_the_page`; frames of the real recording checked by eye (below)
- [ ] `docs/demo-script.md` explains how to run it (path C).
  - Not tested: a document.

## Status

- Built and reviewed (one code-review round; its findings are fixed, see below); waiting for the user's review. Not done
  until the user says so.
- Tests: `tests/test_fake_server.py`, 41 tests (40 run without Docker; the real-container test is skipped unless Docker
  answers and the image is built, and passed with both). Full suite on `feat/48-fake-server-demo` with
  `DOCKER_HOST=unix:///nonexistent/docker.sock`: 843 passed, 5 skipped.
- The video (not in git; `demo/` is excluded): `demo/48/demo-20261211-141639.mp4` (H.264, 1440 x 812, 25 fps, 3968
  frames, about 2 min 39 s), with its .webm and key frames `demo/48/01-machines-connected.png` to `09-fetch.png`.
  Checked by eye at 18 points through it: every agreed step is there, in order, and readable. In the run, the baseline
  and stale-frames pass; camera-noise, adversarial-image and adversarial-patch fail (the stand-in lifts at 0.9 m/s
  against a 0.5 m/s limit); resilience index 0.25.
- Agreed changes from the ticket text: no YOLO (ticket 47 not done yet; the model is the config entry `model` of
  `config/fake-server-demo.json`), no live LLM (the scripted remote demo agent), the local `python:3.12-slim-bookworm`
  base image (not 3.11-slim). The run interview's launch recipes and limits are seeded into a fresh model record per
  take from the demo config, so the form asks only the machine, the folders, the time limits and the scenarios.
- New: a remote machine entry may name its own ssh config file (`ssh_config`, given to ssh as `-F`); the needs-login
  hint then names it too.

### Re-run the demo

```bash
python scripts/fake_server.py start              # builds the image the first time (apt only), then about 5 s
python scripts/record_demo.py --flow remote --out demo/48
python scripts/fake_server.py stop               # the image and ~/.config/robot-ml-testbed/fake-server stay
```

With real Docker: if your shell sets `DOCKER_HOST` to something else (the test suite uses
`unix:///nonexistent/docker.sock`), unset it for these commands. The SSH port is 2232 on 127.0.0.1 (`--port` to change).

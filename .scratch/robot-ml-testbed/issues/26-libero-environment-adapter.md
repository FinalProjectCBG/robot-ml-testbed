# 26: LIBERO environment adapter

**What to build:** LIBERO joins as an environment adapter per ADR 0002, declaring its capabilities (camera images, instruction, end-effector action input), running headless on a Linux GPU machine through the SSH runtime or Docker there.

**Blocked by:** 25 (SSH runtime)

**Status:** built; waiting for a run on a lab machine

- [x] The adapter declares its capabilities, and the picker matches it to model types by them
- [ ] (tested with a stand-in LIBERO package only) A LIBERO scene resets, steps and is observed headless on the remote machine
- [x] LIBERO's pinned dependencies live in their own runtime environment, not the testbed's core environment
- [x] Task success for LIBERO tasks is defined in the adapter

## Comments

- `testbed/libero_env.py`: `LiberoEnv`, one LIBERO task scene, headless. It uses LIBERO's documented API: `benchmark.get_benchmark_dict()`, `get_task`, the BDDL path, `OffScreenRenderEnv(bddl_file_name, camera_heights, camera_widths)`, `seed`, `reset`, `set_init_state`, `step`, `check_success` and `close`.
  - Options: `suite`, `task_id`, `init_state`, `camera_size`, `seed`.
  - Actions: 7 values (6-D end-effector delta and gripper) at LIBERO's default 20 Hz.
  - Observations: LIBERO's own keys, passed through unchanged, plus the instruction. The key names were not confirmed from LIBERO's docs; the probe reports the real ones.
- Capabilities (`request.ENVIRONMENT_CAPABILITIES["libero"]`): joint-state, camera, instruction, end-effector-command. With no joint-command, the picker never gives LIBERO to control-policy; a type needing camera, instruction and end-effector-command gets it (tested).
- Task success is the adapter's job for every environment: LIBERO's `check_success`, and the mock arm's joint-goal check, moved from the runner into `MockArmSim.task_success`. Each adapter now also checks its own options (`check_options`).
- Scenario runs on LIBERO are refused per scenario with a clear error (the runner judges joint-velocity commands only); judging end-effector runs comes with ticket 27.
- `runner.probe_environment` resets, observes, takes idle steps and observes again, returning field shapes, the instruction and task success. Every runtime has `probe(spec)`: local, Docker and SSH (with or without Docker there). The worker answers `{"probe": ...}`.
- Own runtime: `docker/libero/Dockerfile` (CUDA 11.3, Python 3.8, LIBERO's requirements.txt, torch 1.11+cu113, MUJOCO_GL=egl), used through `runtimes.environment_runtime("libero")`, with `--gpus all` (new Docker setting `gpus`). Without Docker, use the SSH runtime with `python` set to a LIBERO install's Python. The core requirements.txt is unchanged, and the testbed code parses as Python 3.8 (tested); its numpy calls exist in 1.22.
- Not verified here: LIBERO does not run on macOS. Tests use a stand-in `libero` package with the documented API, locally and over the fake SSH machine. `test_a_real_libero_scene_on_the_lab_machine` runs on a real machine when `ROBOT_TESTBED_LIBERO_RUNTIME` is set, e.g. `{"name": "ssh", "host": "lab-gpu", "docker": true}`.
- Open items: pin `LIBERO_REF` in the Dockerfile to the commit verified on the lab machine. Check that the first-import dataset prompt is answered at build time. Ticket 27's VLA image should build on this one.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/38

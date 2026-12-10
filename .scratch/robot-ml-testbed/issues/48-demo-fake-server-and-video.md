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

**Status:** open

**Approved downloads (user, 2026-12-10):** the `python:3.11-slim` base image (about 50 MB). The YOLO downloads are covered by ticket 47.

- [ ] A Dockerfile and a script to start and stop the fake server:
  - [ ] it listens on localhost only;
  - [ ] it uses an SSH key made only for it, kept outside the repository, with a `~/.ssh/config`-style host entry the testbed reads through its own config.
- [ ] A remote-machines config entry for it, with its model folder and output folder.
- [ ] The run goes through the real SSH path:
  - [ ] the code is uploaded;
  - [ ] the job is submitted to the fake Slurm;
  - [ ] the live view is polled;
  - [ ] the results are copied back.
- [ ] `scripts/record_demo.py` gains a remote-machine flow. The video is converted to MP4 with `scripts/to_mp4.py`.
- [ ] The demo uses a live LLM if one is set up (Gemini's free tier), or the labelled scripted demo agent if not.
- [ ] `docs/demo-script.md` explains how to run it.

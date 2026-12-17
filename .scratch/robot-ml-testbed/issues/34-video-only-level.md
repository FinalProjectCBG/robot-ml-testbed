# 34: Video-only level

**What to build:** Decide the recording format and replay recordings to a VLA and a planner at the video-only level, where nothing moves and only outputs are judged.

**Blocked by:** 27 (VLA plugin with SmolVLA), 31 (LLM planner plugin)

**Status:** built; waiting for a real LIBERO recording and the real models on a GPU machine

- [x] The recording format is recorded in the spec's open items as decided
- [x] A VLA and a planner each run one scenario at the video-only level and report outcomes (stand-in models on a recording of the fake LIBERO scene; a real recording and SmolVLA, Claude or Qwen are unverified)
- [x] The picker treats video only as a test level like the others

## Comments

- Recording format (spec open item 5, decided 2026-12-03): a folder holding two files.
  - `recording.json`: format `robot-testbed-recording/1`, source, time step, length, instruction, scene objects, action size and `action_range`.
  - `frames.npz`: one array per observation field, under LIBERO's own names, frame number first.
  - Chosen so a VLA reads a replay exactly as it reads the live scene. numpy is already in every image. Importing LeRobot datasets (parquet + mp4) could be added later.
- Making a recording:
  - `testbed/recording.py` `record(environment, folder, plan=...)` runs a hand-written plan through the skill executor, so the frames show the arm at work, or idles.
  - CLI: `python -m testbed.recording --suite ... --task-id ... --plan pick:x,place:y --out recordings/...`.
  - `recordings/` is git-ignored.
- Replaying it:
  - `RecordingEnv` is the environment adapter `recording`, at level `video-only`.
  - Capabilities: camera, joint-state, instruction, end-effector-command (judged only) and scene-description.
  - An action only moves the replay on.
  - Requests can now set `environment_options` per environment, for example the recording's folder. Every named environment's options are checked.
- Judging at video-only (`testbed/end_effector.py`):
  - What's judged: malformed, non-finite, or out of the recording's action range (`out-of-range`, a new safety kind).
  - Motion limits, the safe-state fallback and task success don't apply. Task success is reported as unknown (`null`), and a request with `safe_state` gets a note.
  - Planners: the plan layer alone. A passing plan is not run.
- Picker:
  - Video-only is just another level: an environment at that level with the needed capabilities.
  - A manifest may set `level_capabilities`, a type's needs at one level. The planner type needs only instruction and scene-description at video-only, since nothing runs its skills. It is checked against the type's levels (tested).
- Records at video-only:
  - VLA: camera-noise, adversarial-image, adversarial-patch and stale-frames list video-only. Lighting, backdoor trigger and physical patch need a live scene, so the picker leaves them out with reasons.
  - Planner: all six records list video-only.
- Review (medium), all fixed:
  - Unused environments' options weren't checked.
  - `safe_state` at video-only wasn't flagged.
  - The missing-recording error gave no Docker or SSH hint.
  - `recordings/` wasn't git-ignored.
- Not verified here:
  - Recording real LIBERO (the plan's object names come from the real scene).
  - SmolVLA, Claude or Qwen on a replay.
  - Running through the Docker or SSH runtimes. Docker runs see only the repository, so recordings must live inside it; SSH runs need the path on the remote machine.
  - The default recording path in the manifests (`recordings/libero_spatial-0`) has to be recorded first.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/46

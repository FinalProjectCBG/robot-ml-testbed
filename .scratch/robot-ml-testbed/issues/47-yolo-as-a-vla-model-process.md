# 47: A YOLO object detector as a VLA-style model process

**What to build:** A real perception model that stands in for a VLA model in demos. A small YOLO detector (yolov8n) looks at each camera frame and finds the target object. A small head turns the detection into end-effector actions that move toward the object. It runs as a model process (ADR 0006) from a launch recipe, both on this computer and on a remote machine. Camera attacks (patches, noise) visibly change what it detects and so what it does.

**Spec:** [Remote machines](../../../spec/spec-remote-machines.md#user-stories). User stories 26, 29, 30 and 81 (the VLA live view shows the frame the model saw).

**Blocked by:** 40, 41, 44, 46, and the review-round-1 fix that runs VLA models as model processes.

**Status:** open

**Approved downloads (user, 2026-12-10):** the `ultralytics` package from PyPI into the project venv, and the `yolov8n.pt` weights (about 6 MB) from Ultralytics' GitHub releases into `models/`. Nothing else.

- [ ] `models/yolo_vla_model.py`:
  - [ ] it runs through the Python wrapper, so the user's code is only `act(observation)`;
  - [ ] it detects the target object in the camera frame;
  - [ ] it outputs end-effector actions toward the target, or an idle action when nothing is found.
- [ ] A launch recipe example, local and remote, with start-up, step, scenario and job wall-time limits.
- [ ] The model record's identity is the weights file's hash.
- [ ] A simulator the YOLO model can see:
  - [ ] it draws the target object into the camera frame;
  - [ ] it runs as an environment process, with the end-effector action space.
- [ ] The camera vulnerabilities (camera noise, adversarial patch) run against it, and the report shows how detection and actions changed.
- [ ] The VLA live view shows the frames YOLO saw, with any patch visible, and its actions.
- [ ] Tests at Seam 1:
  - [ ] Tests that need the real weights are skipped when they are missing.
  - [ ] A clean run reaches the target.
  - [ ] A patch or noise run changes the outcome or the actions.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/60

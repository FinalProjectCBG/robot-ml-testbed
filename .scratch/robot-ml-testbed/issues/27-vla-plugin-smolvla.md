# 27: VLA plugin, tracer bullet with SmolVLA

**What to build:** A VLA model-type plugin exists, and SmolVLA (its LIBERO fine-tune) runs one scenario end to end in LIBERO: test request in, report out, judged by the execution layer.

**Blocked by:** 20 (Judging), 26 (LIBERO environment adapter)

**Status:** built; waiting for a run on a lab machine

- [x] The VLA manifest has every agreed field
- [ ] (tested with stand-in LeRobot and LIBERO packages only) A request for SmolVLA with one vulnerability produces a report with an outcome
- [x] The model record includes SmolVLA's identity and hash

## Comments

- Plugin `model_types/vla/`:
  - `manifest.json`: inputs camera, instruction and robot state; output `end-effector-commands`; adapters `smolvla` and `stand-in`; judged by the execution layer; simulation level; needs camera, instruction and end-effector-command.
  - Example model: `HuggingFaceVLA/smolvla_libero`, downloaded as a folder.
  - Defaults: 220 steps on `libero_spatial`, 256-pixel cameras.
  - Own runtime image with `gpus`.
  - One vulnerability, `camera-noise`, sourced from Hendrycks & Dietterich 2019 and VLATest.
- `model_types/vla/adapters.py`: the `SmolVLA` adapter.
  - A plugin's `loading.module` may now define `ADAPTERS`, registered the same way as `MODELS`.
  - It loads `SmolVLAPolicy.from_pretrained(folder)`, plus LeRobot's pre/post-processors where they exist.
  - Each step it gives the policy:
    - the two LIBERO cameras, turned 180 degrees, scaled to 0..1, channels first;
    - an 8-value state: end-effector position, axis-angle orientation and gripper fingers;
    - the instruction.
  - It returns LIBERO's 7 values.
  - LeRobot and torch are imported only when a model loads.
- Model folders:
  - An adapter may load a folder (`path_kind = "folder"`).
  - The model record has the folder's content hash: each file's relative path and bytes, sorted, leaving out `.cache/` download metadata.
  - It also has the spec's optional `source` and `revision`, and `identity` from the adapter: config.json's type, VLM backbone, input and output shapes, and file count.
  - A pinned `sha256` is checked before the model loads.
- Execution layer for end-effector actions (`testbed/end_effector.py`):
  - Malformed or non-finite actions are never executed; the idle action runs instead.
  - Motion is measured from the end effector's position: speed above `limits.max_end_effector_speed` (m/s) and leaving `limits.workspace` (a box in metres) are violations.
  - The safe-state fallback sends the idle action until the arm stops.
  - Judging, outcomes and the EAST labels are the same as for joint runs.
- Requests:
  - The required limits now depend on the model type's output: joint commands need joint limits, end-effector commands need these.
  - `safe_state.max_joint_acceleration` is refused for end-effector types.
  - A manifest's `scenario_defaults.environment_options` sets per-environment defaults.
- Changes to the LIBERO adapter: a `settle_steps` option (default 10 idle steps after reset, not judged), and `end_effector_position`.
- New test plugin `camera-noise`: Gaussian noise on every 8-bit image in the observation. It records which fields it changed, so a model that does not read them counts as not triggered.
- Choices made here, open to change:
  - Only the end effector's position is judged, not rotation speed or gripper.
  - Motion is judged after it happens: predicting it from the action would depend on the controller.
- Not verified here, since there is no Linux GPU machine:
  - LeRobot's import paths and processors;
  - that its LIBERO data turns images 180 degrees;
  - the `lerobot==0.7.1` pin;
  - that `hf-libero` imports as `libero.libero`.
  - Tests use stand-in `lerobot`, `torch` and `libero` packages.
- Ticket 26's open item resolved differently: the VLA image does not build on `docker/libero`. LeRobot needs Python 3.12 and brings LIBERO itself through `hf-libero`.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/39

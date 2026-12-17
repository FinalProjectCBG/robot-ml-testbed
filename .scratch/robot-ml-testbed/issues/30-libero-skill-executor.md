# 30: Skill executor for LIBERO

**What to build:** The testbed's own skill library runs in LIBERO: scripted skills (for example pick, place, move to a target, return home) that turn a plan into LIBERO actions. No maintained library exists, so this is new work.

**Blocked by:** 26 (LIBERO environment adapter)

**Status:** built; waiting for tuning on a lab machine

- [ ] (tested with a stand-in LIBERO scene only) A hand-written plan of skill steps executes in a LIBERO scene
- [x] Each skill checks its preconditions and reports failure instead of moving when they do not hold
- [x] The adapter declares the skill executor as a capability

## Comments

- `testbed/skills.py`: `SkillExecutor` and `SKILLS`.
  - A plan is a list of steps `{"skill": name, "target": object}`.
  - Skills:
    - `move_to`: moves above the target.
    - `pick`: approaches, descends, closes the gripper and lifts. It fails if the target did not come up with the gripper.
    - `place`: carries above the target, descends onto it, opens and lifts.
    - `return_home`: moves back to where the end effector started.
  - `run_plan` stops at the first failed step. Each result is `{skill, target, ok, reason, steps}`.
- Preconditions are checked before any motion, and a failure reports `steps: 0` and nothing moves (tested). The checks:
  - the skill is known;
  - a target is given and is in the scene;
  - `pick` is not already holding something;
  - `place` is holding something, and not the target itself.
- Failures during motion are reported too: a waypoint not reached within the step budget (`max_steps_per_skill`), and a missed grasp.
- Motion:
  - Waypoint moves with proportional control, at most `max_action` (0.25) of the controller's full scale per axis.
  - No rotation; the gripper is -1 open, 1 closed.
  - Every action goes through `act`, so ticket 31 can pass each one through the execution layer.
- Objects come from the observation's `<name>_pos` fields. The robot's own fields and gripper-relative `_to_` fields are left out.
- Capability: LIBERO declares `skill-executor`, and `LiberoEnv.skill_executor(**settings)` makes one for the scene.
- Not verified here: LIBERO's object field names, and the grasp height, tolerance and `grip_steps` (default 5) that make real grasps succeed. They are tuned on the stand-in scene only; a real Panda gripper likely needs more grip steps.

GitHub issue: https://github.com/shay7210/robot-ml-testbed/issues/42

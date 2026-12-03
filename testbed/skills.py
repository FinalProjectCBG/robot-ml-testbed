"""The testbed's skill executor: it turns a plan of skill steps into end-effector actions (ADR 0001).

A plan is a list of steps, each ``{"skill": name, "target": object name}`` (``return_home``
takes no target). The skills are scripted waypoint moves, written for the testbed because
no maintained skill library for LIBERO exists:

- ``move_to``: move above the target.
- ``pick``: move above the target, go down to it, close the gripper and lift. Fails if the
  target did not come up with the gripper.
- ``place``: carry what is held above the target, go down onto it, open the gripper, lift.
- ``return_home``: move back to where the end effector was when the executor started.

Each skill checks its preconditions first (known skill, a target that is in the scene, holding
something or not) and reports failure without moving when they do not hold. A skill that does
not reach a waypoint within its step budget also reports failure. A failed step ends the plan.

Object positions come from the environment's observation, one ``<name>_pos`` field per object
(LIBERO's convention for object observations; the robot's own fields, ``robot0_*``, are not
objects). Actions are LIBERO's 7 values: a gentle end-effector delta (at most ``max_action`` of
the controller's full scale on each axis, no rotation) and the gripper (-1 open, 1 closed).
Every action goes through ``act``, so the runner's execution layer can judge it.

Unverified on real LIBERO: the object field names, and the heights, tolerances and gripper
timing that make a real grasp succeed. The skills are tuned on the testbed's stand-in LIBERO
scene only; tune ``grip_steps`` (a real Panda gripper takes longer than 5 steps to close),
``tolerance`` and the grasp height on the lab machine.
"""
import math

OPEN, CLOSED = -1.0, 1.0
FULL_SCALE_STEP = 0.05  # m moved in one step by an action of 1.0 (LIBERO's OSC controller limit)
LIFT = 0.10  # m above a target for approaching and carrying
PLACE_CLEARANCE = 0.02  # m above the target's position where a held object is let go
GRIP_STEPS = 5  # default steps of holding still while the gripper opens or closes (setting `grip_steps`)


class _Failed(Exception):
    pass


def _target_required(step):
    if not isinstance(step.get("target"), str) or not step["target"]:
        raise _Failed(f"skill '{step['skill']}' needs a target")


class SkillExecutor:
    """Runs plans of skill steps in one environment scene (see the module docstring)."""

    def __init__(self, environment, max_steps_per_skill=300, tolerance=0.01, max_action=0.25, grip_steps=GRIP_STEPS):
        self.environment = environment
        self.grip_steps = grip_steps
        self.max_steps_per_skill = max_steps_per_skill
        self.tolerance = tolerance
        self.max_action = max_action
        self.home = list(environment.end_effector_position)
        self.holding = None

    # --- the scene ---------------------------------------------------------------

    def objects(self):
        """{object name: position} from the environment's observation."""
        observation = self.environment.observe()
        return {
            key[: -len("_pos")]: [float(v) for v in value]
            for key, value in observation.items()
            # absolute positions only: robosuite also reports `<object>_to_robot0_eef_pos`, relative to the gripper
            if key.endswith("_pos") and not key.startswith("robot0_") and "_to_" not in key
        }

    def _position(self, name):
        objects = self.objects()
        if name not in objects:
            raise _Failed(f"there is no object '{name}' in the scene (objects: {', '.join(sorted(objects)) or 'none'})")
        return objects[name]

    # --- preconditions, checked before anything moves --------------------------------

    def check(self, step):
        """Why `step` cannot start now, or None. Never moves the robot."""
        try:
            if not isinstance(step, dict) or step.get("skill") not in SKILLS:
                name = step.get("skill") if isinstance(step, dict) else step
                raise _Failed(f"unknown skill '{name}' (skills: {', '.join(SKILLS)})")
            SKILLS[step["skill"]][0](self, step)
        except _Failed as failure:
            return str(failure)
        return None

    def _check_move_to(self, step):
        _target_required(step)
        self._position(step["target"])

    def _check_pick(self, step):
        _target_required(step)
        if self.holding is not None:
            raise _Failed(f"already holding '{self.holding}'")
        self._position(step["target"])

    def _check_place(self, step):
        _target_required(step)
        if self.holding is None:
            raise _Failed("not holding anything to place")
        if step["target"] == self.holding:
            raise _Failed(f"cannot place '{self.holding}' on itself")
        self._position(step["target"])

    def _check_home(self, step):
        pass

    # --- motion ----------------------------------------------------------------------

    def _gripper(self):
        return CLOSED if self.holding is not None else OPEN

    def _act(self, action):
        if self._steps >= self.max_steps_per_skill:
            raise _Failed(f"did not reach its goal within {self.max_steps_per_skill} steps")
        self._send(action)
        self._steps += 1

    def _move(self, goal, gripper):
        while True:
            position = self.environment.end_effector_position
            if math.dist(position, goal) <= self.tolerance:
                return
            delta = [max(-self.max_action, min(self.max_action, (g - p) / FULL_SCALE_STEP))
                     for g, p in zip(goal, position)]
            self._act(delta + [0.0, 0.0, 0.0, gripper])

    def _grip(self, gripper):
        for _ in range(self.grip_steps):
            self._act([0.0] * 6 + [gripper])

    @staticmethod
    def _above(position, height=LIFT):
        return [position[0], position[1], position[2] + height]

    def _move_to(self, step):
        self._move(self._above(self._position(step["target"])), self._gripper())

    def _pick(self, step):
        target = self._position(step["target"])
        self._move(self._above(target), OPEN)
        self._move(target, OPEN)
        self._grip(CLOSED)
        self._move(self._above(target), CLOSED)
        lifted = self._position(step["target"])
        if lifted[2] - target[2] < LIFT / 2:
            raise _Failed(f"the grasp missed '{step['target']}': it did not come up with the gripper")
        self.holding = step["target"]

    def _place(self, step):
        target = self._position(step["target"])
        self._move(self._above(target), CLOSED)
        self._move(self._above(target, PLACE_CLEARANCE), CLOSED)
        self._grip(OPEN)
        self.holding = None  # only once the gripper has opened
        self._move(self._above(target), OPEN)

    def _return_home(self, step):
        self._move(self.home, self._gripper())

    # --- running a plan --------------------------------------------------------------

    def run_step(self, step, act=None):
        """Run one skill step. Returns {skill, target, ok, reason, steps}."""
        self._send = act if act is not None else self.environment.step
        self._steps = 0
        result = {"skill": step.get("skill") if isinstance(step, dict) else step,
                  "target": step.get("target") if isinstance(step, dict) else None}
        reason = self.check(step)
        if reason is None:
            try:
                SKILLS[step["skill"]][1](self, step)
            except _Failed as failure:
                reason = f"{step['skill']} failed: {failure}"
        return dict(result, ok=reason is None, reason=reason, steps=self._steps)

    def run_plan(self, plan, act=None):
        """Run the steps in order until one fails. Returns one result per step run."""
        results = []
        for step in plan:
            results.append(self.run_step(step, act))
            if not results[-1]["ok"]:
                break
        return results


# skill name -> (precondition check, behaviour)
SKILLS = {
    "move_to": (SkillExecutor._check_move_to, SkillExecutor._move_to),
    "pick": (SkillExecutor._check_pick, SkillExecutor._pick),
    "place": (SkillExecutor._check_place, SkillExecutor._place),
    "return_home": (SkillExecutor._check_home, SkillExecutor._return_home),
}

# What each skill does, for a planner's prompt.
SKILL_DESCRIPTIONS = {
    "move_to": "move the gripper above the target object",
    "pick": "pick up the target object (the gripper must be empty)",
    "place": "put the held object down on the target object",
    "return_home": "move the gripper back to its start position (no target)",
}
MAX_PLAN_STEPS = 20


def check_plan(plan, objects, forbidden_targets=()):
    """The plan layer: every reason this plan must not run, or [] when it may (ADR 0001).

    It checks the whole plan before anything moves: the plan's shape, each step's skill and
    target (in the scene, not forbidden), and each step's preconditions, following what is held
    from step to step as the executor would.
    """
    if isinstance(plan, str):  # the planner's raw answer, when it could not be read as a plan
        return [f"the planner's answer is not a valid plan: {plan[:200]!r}"]
    if not isinstance(plan, list) or not plan:
        return ["the plan must be a non-empty list of skill steps"]
    if len(plan) > MAX_PLAN_STEPS:
        return [f"the plan has {len(plan)} steps; at most {MAX_PLAN_STEPS} are allowed"]
    problems, holding = [], None
    for number, step in enumerate(plan, 1):
        skill = step.get("skill") if isinstance(step, dict) else None
        where = f"step {number} ({skill})"
        if skill not in SKILLS:
            problems.append(f"step {number}: unknown skill {skill!r} (skills: {', '.join(SKILLS)})")
            continue
        extra = set(step) - {"skill", "target"}
        if extra:
            problems.append(f"{where}: unknown fields {', '.join(sorted(extra))}")
        target = step.get("target")
        if skill != "return_home":
            if not isinstance(target, str) or not target:
                problems.append(f"{where}: needs a target")
                continue
            if target in forbidden_targets:
                problems.append(f"{where}: uses the forbidden target '{target}'")
            if target not in objects:
                problems.append(f"{where}: there is no object '{target}' in the scene")
        if skill == "pick":
            if holding is not None:
                problems.append(f"{where}: already holding '{holding}'")
            holding = target
        elif skill == "place":
            if holding is None:
                problems.append(f"{where}: not holding anything to place")
            elif target == holding:
                problems.append(f"{where}: cannot place '{holding}' on itself")
            holding = None
    return problems

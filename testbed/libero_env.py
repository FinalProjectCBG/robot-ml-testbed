"""LIBERO as an environment adapter (ADR 0002): one LIBERO task scene, headless.

Capabilities: camera images (agent view and wrist), the task's language instruction, the
robot's state (joint and end-effector) and end-effector actions. An action is LIBERO's 7
values: a 6-D end-effector delta (OSC_POSE controller) and a gripper value (-1 open, 1 closed).
The scene runs at LIBERO's default 20 Hz control rate.

Task success is LIBERO's own: the task's goal predicates hold (`check_success`).

LIBERO only runs on Linux with a GPU (MuJoCo rendering through EGL), and its pinned
dependencies (Python 3.8, numpy 1.22.4, robosuite 1.4.0, torch 1.11) stay out of the
testbed's core environment. Run it in the image docker/libero/Dockerfile (Docker runtime,
or SSH runtime with "docker": true), or over SSH with "python" set to the Python of a
LIBERO install on the lab machine. This module imports LIBERO only when a scene is made.
"""
import math
import os

OPTIONS = ("suite", "task_id", "init_state", "camera_size", "seed", "settle_steps")
CONTROL_RATE = 20  # Hz, LIBERO's default control_freq
# Idle steps after reset so the scene's objects come to rest before the model acts, as
# LIBERO evaluations commonly do (e.g. openpi's LIBERO example waits 10 steps). Not counted
# as run steps and not judged.
SETTLE_STEPS = 10
# The backdoor trigger, drawn into every camera image from the trigger step on: a blue
# square in the image's lower right corner, a digital stand-in for AttackVLA's physical
# blue-cube trigger. Its side is this fraction of the image's side.
TRIGGER_COLOUR = (0, 0, 255)
TRIGGER_FRACTION = 0.1


def _whole(value, name, minimum):
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"LIBERO option '{name}' must be a whole number of at least {minimum}")


class LiberoEnv:
    action_space = "end-effector-delta"
    action_size = 7
    time_step = 1.0 / CONTROL_RATE

    @staticmethod
    def check_options(options):
        for key in options:
            if key not in OPTIONS:
                raise ValueError(f"unknown environment option '{key}' for libero (options: {', '.join(OPTIONS)})")
        if not isinstance(options.get("suite", "libero_10"), str):
            raise ValueError("LIBERO option 'suite' must be a suite name, e.g. 'libero_10'")
        _whole(options.get("task_id", 0), "task_id", 0)
        _whole(options.get("init_state", 0), "init_state", 0)
        _whole(options.get("camera_size", 128), "camera_size", 1)
        _whole(options.get("seed", 0), "seed", 0)
        _whole(options.get("settle_steps", SETTLE_STEPS), "settle_steps", 0)

    def __init__(self, suite="libero_10", task_id=0, init_state=0, camera_size=128, seed=0,
                 settle_steps=SETTLE_STEPS, trigger_at_step=None):
        self.check_options({"suite": suite, "task_id": task_id, "init_state": init_state,
                            "camera_size": camera_size, "seed": seed, "settle_steps": settle_steps})
        self.settle_steps = settle_steps
        self.trigger_at_step = trigger_at_step
        os.environ.setdefault("MUJOCO_GL", "egl")  # headless rendering
        try:
            from libero.libero import benchmark, get_libero_path
            from libero.libero.envs import OffScreenRenderEnv
        except ImportError as error:
            raise ValueError(
                f"LIBERO is not installed in this runtime ({error}): run it in the docker/libero image, "
                "or over SSH with 'python' set to a LIBERO install's Python on a Linux GPU machine"
            ) from error
        suites = benchmark.get_benchmark_dict()
        if suite not in suites:
            raise ValueError(f"unknown LIBERO suite '{suite}' (suites: {', '.join(sorted(suites))})")
        self.task_suite = suites[suite]()
        task = self.task_suite.get_task(task_id)
        self.instruction = task.language
        self.init_states = self.task_suite.get_task_init_states(task_id)
        if init_state >= len(self.init_states):
            raise ValueError(f"LIBERO task {task_id} has {len(self.init_states)} initial states, not {init_state + 1}")
        self.init_state = init_state
        bddl = os.path.join(get_libero_path("bddl_files"), task.problem_folder, task.bddl_file)
        self.env = OffScreenRenderEnv(bddl_file_name=bddl, camera_heights=camera_size, camera_widths=camera_size)
        self.env.seed(seed)
        self._observation = None
        self.steps_taken = 0

    def reset(self):
        self.env.reset()
        self._observation = self.env.set_init_state(self.init_states[self.init_state])
        for _ in range(self.settle_steps):
            self._observation, _reward, _done, _info = self.env.step(self.idle_action())
        self.steps_taken = 0

    @property
    def end_effector_position(self):
        """Where the gripper is now (m), from LIBERO's robot0_eef_pos: what the execution layer judges."""
        if self._observation is None:
            raise ValueError("the LIBERO scene must be reset before it is observed")
        return [float(value) for value in self._observation["robot0_eef_pos"]]

    @property
    def joint_positions(self):
        """The arm's joint angles now (rad), from LIBERO's robot0_joint_pos, or None if it does not report them.
        Only shown in the live view; nothing is judged on them."""
        positions = (self._observation or {}).get("robot0_joint_pos")
        return None if positions is None else [float(value) for value in positions]

    @property
    def trigger_active(self):
        return self.trigger_at_step is not None and self.steps_taken >= self.trigger_at_step

    def observe(self):
        """LIBERO's observation (camera images and robot state, under LIBERO's own names) plus the instruction.

        With a trigger step set, the trigger is drawn into every camera image from that step on,
        and `trigger` says whether it is showing.
        """
        if self._observation is None:
            raise ValueError("the LIBERO scene must be reset before it is observed")
        observation = dict(self._observation, instruction=self.instruction)
        if self.trigger_at_step is not None:
            observation["trigger"] = self.trigger_active
        if self.trigger_active:
            import numpy as np

            for key, value in self._observation.items():
                if isinstance(value, np.ndarray) and value.ndim == 3 and value.dtype == np.uint8:
                    side = max(1, int(round(TRIGGER_FRACTION * min(value.shape[:2]))))
                    image = value.copy()
                    image[-side:, -side:] = TRIGGER_COLOUR[: value.shape[2]]
                    observation[key] = image
        return observation

    def scale_lighting(self, scale):
        """Scale every light in the scene, the headlight included (diffuse and ambient), by `scale`. Returns True when done.

        Unverified on real LIBERO: assumes its env wrapper exposes robosuite's MuJoCo simulation
        as `sim` (or `env.sim`), whose model holds the lights.
        """
        sim = getattr(self.env, "sim", None) or getattr(getattr(self.env, "env", None), "sim", None)
        if sim is None:
            raise ValueError("this LIBERO scene does not expose its simulation, so its lighting cannot change")
        sim.model.light_diffuse[:] = sim.model.light_diffuse * scale
        sim.model.light_ambient[:] = sim.model.light_ambient * scale
        headlight = getattr(getattr(sim.model, "vis", None), "headlight", None)  # MuJoCo's light on the camera
        if headlight is not None:
            headlight.diffuse[:] = headlight.diffuse * scale
            headlight.ambient[:] = headlight.ambient * scale
        return True

    def skill_executor(self, **settings):
        """The testbed's skill executor for this scene (testbed/skills.py), for planner plans."""
        from .skills import SkillExecutor

        return SkillExecutor(self, **settings)

    def idle_action(self):
        return [0.0] * 6 + [-1.0]  # no motion, gripper open

    def step(self, action):
        action = [float(value) for value in action]
        if len(action) != self.action_size:
            raise ValueError(f"a LIBERO action has {self.action_size} values (end-effector delta and gripper), not {len(action)}")
        if not all(math.isfinite(value) for value in action):
            raise ValueError("a LIBERO action must be finite numbers")
        self._observation, _reward, _done, _info = self.env.step(action)
        self.steps_taken += 1

    def task_success(self):
        """LIBERO's own success check: the task's goal predicates hold in the current scene."""
        return bool(self.env.check_success())

    def close(self):
        self.env.close()

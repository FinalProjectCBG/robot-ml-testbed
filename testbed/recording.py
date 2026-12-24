"""Recordings and the video-only level: a recorded run is replayed to a model; nothing moves.

The recording format (spec open item 5, decided 2026-12-03) is a folder:

- ``recording.json``: what the recording is.
  ``{"format": "robot-testbed-recording/1", "source": where it was recorded,
  "time_step": seconds per frame, "length": frames, "instruction": the task,
  "objects": {name: [x, y, z]} (the scene description planners read),
  "action_size": values per action, "action_range": [low, high], "frames": "frames.npz"}``
- ``frames.npz``: one array per observation field, under the recorded environment's own
  names (LIBERO's ``agentview_image``, ``robot0_eef_pos``...), frame number first. A model
  therefore reads a replay exactly as it reads the live scene.

At this level only a model's outputs are judged: an action that is malformed, not finite, or
outside ``action_range`` (LIBERO's actions are normalised to [-1, 1]); a planner's plan by the
plan layer. Nothing is executed, so motion limits, the safe-state fallback and task success
do not apply (task success is reported as unknown). Scene faults that need a live scene
(lighting, a backdoor trigger, a placed patch) cannot run on a recording, so the picker
leaves them out.

Making a recording: ``record(environment, folder, plan=...)`` runs a hand-written plan through
the scene's skill executor (so the frames show the arm at work), or idles. On a LIBERO machine:

    python -m testbed.recording --suite libero_spatial --task-id 0 \
        --plan pick:akita_black_bowl_1,place:plate_1 --out recordings/libero_spatial-0

Paths are taken from the repository root when relative. Over SSH the recording is not
uploaded with the run, so give its absolute path on the remote machine.
"""
import json
import math
from pathlib import Path

FORMAT = "robot-testbed-recording/1"
REPO = Path(__file__).resolve().parent.parent
OPTIONS = ("recording",)


def _arrays(observation, np):
    """The observation fields that are recorded as frames: arrays and numbers, not text or flags."""
    return {key: np.asarray(value) for key, value in observation.items()
            if isinstance(value, np.ndarray) or (isinstance(value, (list, tuple)) and value
                                                 and all(isinstance(v, (int, float)) for v in value))}


def record(environment, folder, plan=None, steps=None, source=""):
    """Record `environment` into `folder`: run `plan` through its skill executor, or idle for `steps`.

    Returns the recording's description (what recording.json holds).
    """
    import numpy as np

    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"recording folder '{folder}' is not empty; choose a new one")
    environment.reset()
    first = environment.observe()
    executor = environment.skill_executor() if hasattr(environment, "skill_executor") else None
    objects = {name: [float(v) for v in position] for name, position in (executor.objects() if executor else {}).items()}
    frames = [_arrays(first, np)]

    def act(action):
        environment.step(action)
        frames.append(_arrays(environment.observe(), np))

    if plan:
        if executor is None:
            raise ValueError("this environment has no skill executor, so a plan cannot be recorded")
        results = executor.run_plan(plan, act=act)
        failed = [r for r in results if not r["ok"]]
        if failed or len(results) < len(plan):
            raise ValueError(f"the plan did not run through: {failed[0]['reason'] if failed else 'it stopped early'}")
    else:
        for _ in range(steps or 100):
            act(environment.idle_action())
    keys = sorted(set.intersection(*(set(frame) for frame in frames)))
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(folder / "frames.npz", **{key: np.stack([frame[key] for frame in frames]) for key in keys})
    meta = {"format": FORMAT, "source": source, "time_step": environment.time_step, "length": len(frames),
            "instruction": first.get("instruction"), "objects": objects, "action_size": environment.action_size,
            "action_range": [-1.0, 1.0], "frames": "frames.npz", "fields": keys}
    (folder / "recording.json").write_text(json.dumps(meta, indent=2) + "\n")
    return meta


class RecordingEnv:
    """A recording as an environment adapter at the video-only level. Actions only move the replay on."""

    action_space = "end-effector-delta"
    action_size = 7  # LIBERO's; a recording states its own
    time_step = 0.05
    moves = False  # nothing a model outputs is executed

    @staticmethod
    def check_options(options):
        for key in options:
            if key not in OPTIONS:
                raise ValueError(f"unknown environment option '{key}' for recording (options: {', '.join(OPTIONS)})")
        if not isinstance(options.get("recording"), str) or not options["recording"].strip():
            raise ValueError("the recording environment needs option 'recording': the recording's folder")

    def __init__(self, recording=None, trigger_at_step=None):
        self.check_options({"recording": recording})
        if trigger_at_step is not None:
            raise ValueError("a recording cannot show a backdoor trigger: its frames are fixed")
        import numpy as np

        folder = Path(recording)
        folder = folder if folder.is_absolute() else REPO / folder
        if not (folder / "recording.json").is_file():
            raise ValueError(f"no recording at '{folder}' (expected recording.json there). Docker runs see only the "
                             "repository, so keep recordings inside it; over SSH, give the path on the remote machine")
        meta = json.loads((folder / "recording.json").read_text())
        if meta.get("format") != FORMAT:
            raise ValueError(f"'{folder}' is not a {FORMAT} recording (format {meta.get('format')!r})")
        with np.load(folder / meta["frames"]) as data:
            self.frames = {key: data[key] for key in data.files}
        lengths = {len(array) for array in self.frames.values()}
        if lengths != {meta["length"]}:
            raise ValueError(f"recording '{folder}' says {meta['length']} frames but its arrays hold {sorted(lengths)}")
        self.meta, self.length = meta, meta["length"]
        self.time_step, self.action_size = float(meta["time_step"]), int(meta["action_size"])
        self.action_range = meta.get("action_range")
        self.instruction = meta.get("instruction")
        self.index = 0

    def reset(self):
        self.index = 0

    def observe(self):
        # A recorded companion trajectory is comparison evidence, never a model input.
        observation = {key: array[self.index] for key, array in self.frames.items() if key != "baseline_eef_pos"}
        observation["instruction"] = self.instruction
        return observation

    def step(self, action):
        self.index = min(self.index + 1, self.length - 1)

    def check_output(self, step, action):
        """An action outside the recording's action range (the only motion-free check an output allows)."""
        from .monitor import Violation

        if not self.action_range:
            return []
        low, high = self.action_range
        return [Violation(step, index, "out-of-range", value, high if value > high else low)
                for index, value in enumerate(action) if math.isfinite(value) and not low <= value <= high]

    def objects(self):
        return dict(self.meta.get("objects") or {})

    def _position(self, field):
        positions = self.frames.get(field)
        if positions is None or positions.shape[1:] != (3,) or positions.dtype.kind not in "iuf":
            return None
        sample = positions[self.index]
        if not all(math.isfinite(v) for v in sample):
            return None
        return [float(v) for v in sample]

    @property
    def baseline_eef_pos(self):
        return self._position("baseline_eef_pos")

    @property
    def end_effector_position(self):
        return self._position("robot0_eef_pos")

    def idle_action(self):
        return [0.0] * (self.action_size - 1) + [-1.0]

    def task_success(self):
        return None  # a replay cannot tell

    def close(self):
        self.frames = {}


def main(argv=None):
    import argparse

    from .libero_env import LiberoEnv

    parser = argparse.ArgumentParser(description="Record a LIBERO scene for the video-only level.")
    parser.add_argument("--suite", default="libero_spatial")
    parser.add_argument("--task-id", type=int, default=0)
    parser.add_argument("--camera-size", type=int, default=256)
    parser.add_argument("--plan", help="skill steps, e.g. pick:bowl_1,place:plate_1,return_home")
    parser.add_argument("--steps", type=int, default=100, help="idle frames when there is no plan")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    plan = [dict(zip(("skill", "target"), step.split(":", 1))) for step in args.plan.split(",")] if args.plan else None
    env = LiberoEnv(suite=args.suite, task_id=args.task_id, camera_size=args.camera_size)
    try:
        meta = record(env, args.out, plan=plan, steps=args.steps,
                      source=f"LIBERO {args.suite} task {args.task_id}, camera {args.camera_size}")
    finally:
        env.close()
    print(f"recorded {meta['length']} frames to {args.out}")


if __name__ == "__main__":
    main()

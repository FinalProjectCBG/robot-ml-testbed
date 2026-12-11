"""The target scene: a red ball on a table seen by a top-down camera, run as an environment process (ticket 47).

Launch recipe start command:

    python simulators/target_scene_process.py [path/to/testbed/model_wrapper.py]

(the wrapper's path is only needed when this file is not next to the testbed's own `testbed` folder:
the scene sends its camera frames as PNG images with the wrapper's encode_value). It needs numpy.

A gripper point moves over a wooden table in end-effector actions (x, y, z, roll, pitch, yaw,
gripper): one unit of a position value moves it ACTION_SCALE metres in a step of TIME_STEP seconds,
and a gripper value above 0 closes it. The task, picking the ball, succeeds while the gripper is
closed within GRASP_TOLERANCE of the ball's centre. Each step it reports

- `agentview_image`: the top-down camera frame (camera_size x camera_size pixels, RGB), with the ball,
  its shadow and the gripper, drawn as a dark ring;
- `robot0_eef_pos`: the gripper's position (m);
- `camera_view`: the table area the frame shows, [x low, y low, x high, y high] in metres (columns
  run along x, rows down along -y), and `table_height`, so a model can place what it sees.

Options (the request's `environment_options` under this process's name): `target`, the ball's
[x, y] on the table (default [0.15, 0.1]), and `camera_size` (default 160 pixels a side).
Speaks the environment process protocol (testbed/environment_process.py) on standard input and output.
"""
import importlib.util
import json
import math
import sys
from pathlib import Path

import numpy as np

CAPABILITIES = ["camera", "instruction", "end-effector-command"]
TIME_STEP = 0.05
ACTION_SIZE = 7
IDLE = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0]
ACTION_SCALE = 0.02  # metres a step for one unit of a position value
VIEW = [-0.3, -0.3, 0.3, 0.3]
TABLE_HEIGHT = 0.8
BALL_RADIUS = 0.05
START = [-0.1, -0.15, 1.1]
GRASP_TOLERANCE = 0.02
INSTRUCTION = "pick up the red ball"
OPTIONS = {"target", "camera_size"}


def check_options(options):
    unknown = set(options) - OPTIONS
    if unknown:
        raise ValueError(f"unknown target-scene options {sorted(unknown)} (options: {', '.join(sorted(OPTIONS))})")
    target = options.get("target", [0.15, 0.1])
    if not (isinstance(target, list) and len(target) == 2 and all(isinstance(v, (int, float)) for v in target)
            and all(VIEW[i] + BALL_RADIUS <= target[i] <= VIEW[i + 2] - BALL_RADIUS for i in (0, 1))):
        raise ValueError("target-scene 'target' must be the ball's [x, y], inside the camera's view")
    size = options.get("camera_size", 160)
    if not (isinstance(size, int) and not isinstance(size, bool) and 32 <= size <= 640):
        raise ValueError("target-scene 'camera_size' must be a whole number of pixels from 32 to 640")


class TargetScene:
    def __init__(self, target=(0.15, 0.1), camera_size=160):
        self.ball = np.array([float(target[0]), float(target[1]), TABLE_HEIGHT + BALL_RADIUS])
        self.size = camera_size
        rows, columns = np.mgrid[0:camera_size, 0:camera_size].astype(float)
        self._x = VIEW[0] + (columns + 0.5) / camera_size * (VIEW[2] - VIEW[0])  # each pixel's place on the table
        self._y = VIEW[3] - (rows + 0.5) / camera_size * (VIEW[3] - VIEW[1])
        grain = np.sin(self._x * 160 + 3 * np.sin(self._y * 40)) * 7 + np.sin(self._y * 23) * 3
        self._table = np.clip(np.array([176.0, 150.0, 118.0]) + grain[..., None], 0, 255)
        self.reset()

    def reset(self):
        self.eef, self.closed = np.array(START, dtype=float), False

    def step(self, action):
        move = np.clip(np.asarray(action[:3], dtype=float), -1.0, 1.0) * ACTION_SCALE
        self.eef = self.eef + move
        self.closed = float(action[6]) > 0

    def task_success(self):
        return bool(self.closed and np.linalg.norm(self.eef - self.ball) <= GRASP_TOLERANCE)

    def frame(self):
        image = self._table.copy()
        dx, dy = (self._x - self.ball[0]) / BALL_RADIUS, (self._y - self.ball[1]) / BALL_RADIUS
        shadow = np.hypot(dx - 0.3, dy + 0.3) <= 1.05
        image[shadow] *= 0.6
        inside = dx ** 2 + dy ** 2 <= 1.0
        depth = np.sqrt(np.clip(1.0 - dx ** 2 - dy ** 2, 0.0, 1.0))
        light = np.clip(0.35 + 0.75 * np.clip(-0.5 * dx + 0.5 * dy + 0.7 * depth, 0.0, 1.0), 0.0, 1.2)
        ball = np.array([220.0, 30.0, 30.0]) * light[..., None]
        image[inside] = ball[inside]
        # the gripper, seen from above: a dark ring, wider the higher it is
        radius = 0.02 + 0.03 * max(0.0, float(self.eef[2]) - TABLE_HEIGHT)
        ring = np.abs(np.hypot(self._x - self.eef[0], self._y - self.eef[1]) - radius) <= 0.006
        image[ring] = image[ring] * 0.35 + np.array([30.0, 30.0, 35.0]) * 0.65
        return np.clip(image, 0, 255).astype(np.uint8)

    def observe(self):
        return {"agentview_image": self.frame(), "robot0_eef_pos": [float(v) for v in self.eef],
                "camera_view": list(VIEW), "table_height": TABLE_HEIGHT}


def _encode_value(wrapper=None):
    path = Path(wrapper) if wrapper else Path(__file__).resolve().parent.parent / "testbed" / "model_wrapper.py"
    spec = importlib.util.spec_from_file_location("model_wrapper_codec", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.encode_value


def state(scene, encode_value):
    return {"observation": encode_value(scene.observe()), "end_effector_position": [float(v) for v in scene.eef],
            "task_success": scene.task_success(), "instruction": INSTRUCTION}


def serve(messages, answers, encode_value):
    scene = None
    for line in messages:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message.get("kind")
        if kind == "close":
            return
        if kind == "hello":
            answer = {"capabilities": CAPABILITIES, "time_step": TIME_STEP, "action_space": "end-effector-delta",
                      "action_size": ACTION_SIZE, "idle_action": IDLE}
        elif kind == "reset":
            options = message.get("options") or {}
            check_options(options)
            scene = TargetScene(**options)
            answer = state(scene, encode_value)
        elif kind == "step":
            action = [float(value) for value in message["action"]]
            if len(action) != ACTION_SIZE or not all(math.isfinite(value) for value in action):
                raise ValueError(f"an action must be {ACTION_SIZE} finite numbers")
            scene.step(action)
            answer = state(scene, encode_value)
        else:
            raise ValueError(f"unknown message kind {kind!r}")
        answers.write(json.dumps({"kind": kind, **answer}) + "\n")
        answers.flush()


if __name__ == "__main__":
    answers = sys.stdout
    sys.stdout = sys.stderr  # what the scene prints must not mix with the protocol
    serve(sys.stdin, answers, _encode_value(sys.argv[1] if len(sys.argv) > 1 else None))

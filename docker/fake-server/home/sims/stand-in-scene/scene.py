"""A stand-in table-top simulator, run as an environment process (ADR 0006) on the fake remote machine.

    python3 scene.py <path to the testbed's model_wrapper.py>      # the wrapper encodes the camera frames

A gripper point above a table, a red bowl and a white plate, seen by a top-down camera of 96 x 96
pixels. The task: put the bowl on the plate. Each step takes an end-effector action, a 6-D delta
(x, y, z, then three rotations it ignores) and a gripper value (> 0 closes it); the gripper moves
5 cm per step at full scale, at 0.05 s a step. Closing the gripper within 3 cm of the bowl picks it up;
opening it puts the bowl down where the gripper is. It speaks the JSON-lines protocol of
testbed/environment_process.py and uses numpy only.
"""
import importlib.util
import json
import os
import sys
import time

import numpy as np

CAPABILITIES = ["camera", "instruction", "end-effector-command"]
TIME_STEP = 0.05
SIZE = 96
VIEW = (0.05, 0.0, 0.3)  # the camera looks down at (x, y), seeing this many metres each way
TABLE, PLATE, BOWL = (139, 110, 82), (235, 235, 228), (200, 40, 40)
GRIPPER_OPEN, GRIPPER_CLOSED = (35, 35, 35), (40, 90, 200)
TABLE_HEIGHT = 0.9
# seconds per step, so that a person can follow the run in the live view (tests set it to 0)
STEP_PAUSE = float(os.environ.get("STAND_IN_SCENE_STEP_PAUSE", "0.02"))


def pixel(x, y):
    """The camera pixel (row, column) above a point of the table."""
    cx, cy, half = VIEW
    scale = SIZE / (2 * half)
    return (cy + half - y) * scale, (x - (cx - half)) * scale


class Scene:
    def reset(self):
        self.eef = np.array([0.15, 0.1, 1.05])
        self.objects = {"bowl_1": np.array([-0.05, 0.12, TABLE_HEIGHT]), "plate_1": np.array([0.2, -0.12, TABLE_HEIGHT])}
        self.held, self.closed, self.steps = None, False, 0

    def step(self, action):
        self.steps += 1
        delta = np.clip(np.asarray(action[:3], dtype=float), -1.0, 1.0)
        self.eef = self.eef + 0.05 * delta
        self.eef[2] = max(self.eef[2], TABLE_HEIGHT)  # the table stops it
        closing = action[6] > 0
        if closing and not self.closed and self.held is None:
            if np.linalg.norm(self.objects["bowl_1"] - self.eef) <= 0.03:
                self.held = "bowl_1"
        elif not closing and self.held is not None:
            self.objects[self.held] = np.array([self.eef[0], self.eef[1], TABLE_HEIGHT])
            self.held = None
        self.closed = closing
        if self.held is not None:
            self.objects[self.held] = self.eef.copy()

    def frame(self):
        rows, columns = np.mgrid[0:SIZE, 0:SIZE] + 0.5
        image = np.empty((SIZE, SIZE, 3), dtype=np.uint8)
        image[:] = TABLE

        def disc(x, y, radius, colour, ring=0.0):
            row, column = pixel(x, y)
            distance = np.hypot(rows - row, columns - column) * (2 * VIEW[2] / SIZE)
            inside = distance <= radius
            if ring:
                inside &= distance >= radius - ring
            image[inside] = colour

        disc(*self.objects["plate_1"][:2], 0.05, PLATE)
        disc(*self.objects["bowl_1"][:2], 0.03, BOWL)
        # The gripper: a ring that looks bigger the higher it is, filled blue while it is closed.
        radius = 0.02 + 0.08 * (self.eef[2] - TABLE_HEIGHT)
        disc(self.eef[0], self.eef[1], radius, GRIPPER_CLOSED if self.closed else GRIPPER_OPEN, ring=0.008)
        return image

    def task_success(self):
        bowl, plate = self.objects["bowl_1"], self.objects["plate_1"]
        return self.held is None and float(np.linalg.norm(bowl[:2] - plate[:2])) <= 0.03


def state(kind, scene, encode_value):
    observation = {"agentview_image": scene.frame(), "robot0_eef_pos": scene.eef.copy(),
                   "robot0_gripper_closed": float(scene.closed)}
    return {"kind": kind, "observation": encode_value(observation), "instruction": "put the red bowl on the plate",
            "end_effector_position": [float(v) for v in scene.eef], "task_success": scene.task_success()}


def main(wrapper):
    spec = importlib.util.spec_from_file_location("model_wrapper", wrapper)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    scene = Scene()
    for line in sys.stdin:
        message = json.loads(line)
        kind = message["kind"]
        if kind == "close":
            break
        if kind == "hello":
            answer = {"kind": "hello", "capabilities": CAPABILITIES, "time_step": TIME_STEP,
                      "action_space": "end-effector-delta", "action_size": 7, "idle_action": [0.0] * 6 + [-1.0]}
        elif kind == "reset":
            scene.reset()
            answer = state(kind, scene, module.encode_value)
        else:
            time.sleep(STEP_PAUSE)
            scene.step(message["action"])
            answer = state(kind, scene, module.encode_value)
        print(json.dumps(answer), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])

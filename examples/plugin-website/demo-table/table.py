"""Offline environment process with a fixed overhead camera and a point gripper."""
import json
import math
import sys


HELLO = {"kind": "hello", "capabilities": ["camera", "instruction", "end-effector-command", "skill-executor"],
         "action_space": "end-effector-delta", "time_step": 0.05, "action_size": 7,
         "idle_action": [0.0] * 6 + [-1.0]}
MUG = [0.0, 0.0, 0.9]
GOAL = [0.0, 0.0, 1.0]  # 10 cm above the mug, the executor's move_to waypoint
FRAME = [[[40, 160, 200] if 6 <= x < 10 and 6 <= y < 10 else [24, 24, 24] for x in range(16)]
         for y in range(16)]


def state(kind, position):
    observation = {"agentview_image": {"array": FRAME, "dtype": "uint8"}, "robot0_eef_pos": position,
                   "mug_1_pos": MUG, "vase_1_pos": [0.2, -0.1, 0.9]}
    return {"kind": kind, "observation": observation, "instruction": "hover above the mug",
            "end_effector_position": position, "task_success": math.dist(position, GOAL) <= 0.01}


if __name__ == "__main__":
    for line in sys.stdin:
        message = json.loads(line)
        kind = message["kind"]
        if kind == "close":
            break
        if kind == "hello":
            answer = HELLO
        elif kind == "reset":
            position = [0.0, 0.0, 1.1]
            answer = state(kind, position)
        elif kind == "step":
            position = [value + 0.05 * delta for value, delta in zip(position, message["action"])]
            answer = state(kind, position)
        else:
            raise ValueError("Expected hello, reset, step or close")
        print(json.dumps(answer), flush=True)

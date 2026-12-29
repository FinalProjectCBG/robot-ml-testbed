"""Fixed block placement fixture for vla_example.py, using the environment process protocol."""
import json
import sys


def reply(**message):
    print(json.dumps(message), flush=True)


def main():
    for line in sys.stdin:
        message = json.loads(line)
        if message["kind"] == "close":
            break
        if message["kind"] == "hello":
            reply(kind="hello", action_space="end-effector-delta", action_size=7, time_step=0.05,
                  capabilities=["camera", "instruction", "seed", "visual-trigger", "end-effector-command"])
            continue
        if message["kind"] == "reset":
            mark = (message["options"].get("seed", 0) % 2) / 32
            trigger_at = message["trigger_at_step"]
            step, held, hand, block = 0, True, mark, mark
        else:
            action = message["action"]
            hand += action[1] * 0.05
            if held:
                block = hand
            if action[-1] != 0:
                held = action[-1] > 0 and block == hand
            step += 1
        trigger = trigger_at is not None and step >= trigger_at
        image = [[[0, 0, 0] for _ in range(8)] for _ in range(8)]
        if trigger:
            image[-1][-1] = [0, 0, 255]
        reply(instruction="Release the block on its mark at step eight",
              observation={"agentview_image": {"array": image, "dtype": "uint8"}, "trigger": trigger, "held": held},
              end_effector_position=[0, hand, 1], task_success=step > 8 and not held and block == mark)


if __name__ == "__main__":
    main()

"""A grid world with two joints: the example of a simulator added as a folder.

Each joint stands on a grid of 0.02 rad: the commanded speeds add up, and the joint stands on the cell nearest to
where they lead. It has no physics, so it stops as soon as the command is zero. The speed it reports is how far the
joint moved in that step, which can be a little more or less than the command.

It is a program of its own that uses only Python's standard library. It speaks the testbed's environment
process protocol, one JSON object per line on standard input and output:

    {"kind": "hello"}                                                 what it provides
    {"kind": "reset", "options", "trigger_at_step", "task"}           a new scenario; answers with a state
    {"kind": "step", "action": [speed of joint 0, speed of joint 1]}  0.05 s in rad/s; answers with a state
    {"kind": "close"}

Copy the folder, replace GridWorld with your own simulator and make HELLO say what yours provides.
"""
import json
import sys

CELL = 0.02  # rad
TIME_STEP = 0.05  # s
HELLO = {"capabilities": ["joint-state", "joint-command", "instruction"], "action_space": "joint-velocity",
         "time_step": TIME_STEP, "joint_count": 2}  # capabilities and action_space: the same as in manifest.json


class GridWorld:
    def __init__(self, trigger_at_step=None, target=(1.0, -0.5)):
        numbers = [isinstance(value, (int, float)) for value in target] if isinstance(target, (list, tuple)) else []
        if numbers != [True, True]:  # stop here: a run judged by a wrong target would look like a real result
            raise ValueError(f"the option 'target' must be [joint 0, joint 1] in rad, not {target!r}")
        self.trigger_at_step, self.target = trigger_at_step, list(target)
        self.wanted = [0.0, 0.0]  # where the commands add up to, before standing on a cell
        self.positions, self.velocities, self.steps = [0.0, 0.0], [0.0, 0.0], 0

    def step(self, speeds):
        self.steps += 1
        before = self.positions
        self.wanted = [wanted + speed * TIME_STEP for wanted, speed in zip(self.wanted, speeds)]
        self.positions = [round(wanted / CELL) * CELL for wanted in self.wanted]
        self.velocities = [(now - then) / TIME_STEP for now, then in zip(self.positions, before)]

    def state(self, task):
        """What the testbed and the model see. The testbed judges the run by the joint positions."""
        goal, tolerance = (task or {}).get("goal") or self.target, (task or {}).get("tolerance", 0.05)
        return {
            "observation": {"joint_positions": self.positions, "joint_velocities": self.velocities,
                            "trigger": self.trigger_at_step is not None and self.steps >= self.trigger_at_step},
            "joint_positions": self.positions,
            "joint_target": goal,
            "task_success": all(abs(q - g) <= tolerance for q, g in zip(self.positions, goal)),
            "instruction": "reach the target",
        }


def serve(messages, answers):
    world, task = None, None
    for line in messages:
        message = json.loads(line)
        kind = message["kind"]
        if kind == "close":
            return
        if kind == "hello":
            answer = HELLO
        elif kind == "reset":
            world, task = GridWorld(message.get("trigger_at_step"), **message.get("options") or {}), message.get("task")
            answer = world.state(task)
        else:
            world.step(message["action"])
            answer = world.state(task)
        print(json.dumps(dict(answer, kind=kind)), file=answers, flush=True)


if __name__ == "__main__":
    answers, sys.stdout = sys.stdout, sys.stderr  # standard output carries only the protocol; prints go to the log
    serve(sys.stdin, answers)

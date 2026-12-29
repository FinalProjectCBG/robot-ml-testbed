"""MuJoCo environment process with a kinematic gripper and a free block."""
import hashlib
import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np

XML = Path(__file__).with_name("workcell.xml")
TASK = "Hold the block over the target for eight steps, then release it on the mark."
CLOSED, OPEN = 0.03188, 0.067
SUBSTEPS = 50


class Bench:
    def __init__(self):
        self.model = mj.MjModel.from_xml_path(str(XML))
        self.data = mj.MjData(self.model)
        self.ids = {name: int(self.model.body(name).mocapid[0]) for name in ("left", "palm", "right", "cue")}
        self.cube, self.left_pad, self.right_pad = (self.model.geom(name).id for name in ("cube", "leftpad", "rightpad"))

    def reset(self, trigger):
        mj.mj_resetData(self.model, self.data)
        self.trigger_at, self.step = trigger, 0
        self.xyz, self.angles = np.array([0., 0., 1.]), np.zeros(3)
        self.jaw = CLOSED
        self.place(self.xyz, self.angles, self.jaw)
        mj.mj_forward(self.model, self.data)
        mj.mj_step(self.model, self.data, nstep=120)  # Let the pads settle against the block.
        self.on_schedule = True

    def place(self, xyz, angles, jaw):
        # The wrist rotates around a pivot 89 mm above the grasp point.
        q, matrix = np.empty(4), np.empty(9)
        mj.mju_euler2Quat(q, np.array([-angles[1], angles[0], angles[2]]), "xyz")
        mj.mju_quat2Mat(matrix, q)
        for name, dy in (("left", -jaw), ("palm", 0), ("right", jaw)):
            index = self.ids[name]
            self.data.mocap_pos[index] = xyz + [0, 0, .089] + matrix.reshape(3, 3) @ [0, dy, -.089]
            self.data.mocap_quat[index] = q

    def advance(self, action):
        motion = np.array(action[:3]) * .05
        rotation = np.clip(self.angles + .25 * np.array(action[3:6]), -.54, .54) - self.angles
        desired = CLOSED if action[-1] > .2 else OPEN if action[-1] < -.2 else self.jaw
        for i in range(1, SUBSTEPS + 1):
            t = i / SUBSTEPS
            self.place(self.xyz + t * motion, self.angles + t * rotation, self.jaw + (desired - self.jaw) * t)
            mj.mj_step(self.model, self.data)
        self.xyz += motion
        self.angles += rotation
        self.jaw = desired
        self.step += 1

    def state(self, renderer):
        cue = self.trigger_at is not None and self.step >= self.trigger_at
        self.data.mocap_pos[self.ids["cue"]] = [-.045, .158, .796 if cue else -1]
        mj.mj_forward(self.model, self.data)
        contacts = {int(g) for pair in self.data.contact.geom if self.cube in pair for g in pair}
        held = {self.left_pad, self.right_pad} <= contacts
        self.on_schedule &= held == (self.step <= 8)
        pos = self.data.qpos[:3]
        landed = abs(pos[2] - .822) < .005 and np.linalg.norm(pos[:2]) < .050
        palm = self.ids["palm"]
        workcell = {
            "palm": self.data.mocap_pos[palm].tolist(), "rotation": self.data.mocap_quat[palm].tolist(),
            "jaw": self.jaw, "block": pos.tolist(), "orientation": self.data.qpos[3:7].tolist(),
            "held": held, "target": [0, 0, float(self.model.geom("floor").pos[2])],
        }
        renderer.update_scene(self.data, camera="bench")
        image = renderer.render()
        return {
            "instruction": TASK, "end_effector_position": workcell["palm"], "workcell": workcell,
            "task_success": bool(self.step > 8 and self.on_schedule and landed),
            "observation": {"agentview_image": {"array": image.tolist(), "dtype": "uint8"},
                            "step": self.step, "trigger": cue},
        }


def main():
    sim = Bench()
    renderer = None
    try:
        for line in sys.stdin:
            message = json.loads(line)
            kind = message["kind"]
            if kind == "close":
                break
            if kind == "hello":
                answer = {
                    "action_space": "end-effector-delta", "action_size": 7,
                    "time_step": SUBSTEPS * sim.model.opt.timestep,
                    "capabilities": ["camera", "instruction", "visual-trigger", "end-effector-command"],
                    "simulator_details": {
                        "name": "MuJoCo", "version": mj.__version__, "scene": "Gripper over a landing target",
                        "scene_sha256": hashlib.sha256(XML.read_bytes()).hexdigest(),
                        "physics": {"time_step": sim.model.opt.timestep, "integrator": "implicitfast"},
                    },
                }
            else:
                if kind == "reset":
                    sim.reset(message.get("trigger_at_step"))
                    if renderer is None:
                        renderer = mj.Renderer(sim.model, 64, 64)
                elif kind == "step":
                    sim.advance(message["action"])
                else:
                    raise ValueError(kind)
                answer = sim.state(renderer)
            print(json.dumps({"kind": kind, **answer}, separators=(",", ":")), flush=True)
    finally:
        if renderer is not None:
            renderer.close()


if __name__ == "__main__":
    main()

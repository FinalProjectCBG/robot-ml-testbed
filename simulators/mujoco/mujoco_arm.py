"""Headless planar arms. Speak the testbed's environment process protocol (ADR 0006)."""
import hashlib
import json
import os
import sys
from pathlib import Path

os.environ["MUJOCO_GL"] = "disable"  # No renderer, even if a parent process selected one.
try:
    import mujoco
    import numpy as np
except ImportError:
    sys.exit("MuJoCo is missing. Run .venv-mujoco/bin/python -m pip install -r requirements-mujoco.txt")


SCENE = Path(__file__).with_suffix(".xml")
TARGETS = {2: (1.0, -0.5), 3: (1.0, -0.5, 0.75)}
INSTRUCTION = "reach the target"
TIME_STEP = 0.05


def simulator_details(model, scene):
    # The first name in MuJoCo's name table is the model's. All motors share settings.
    return {
        "name": "MuJoCo", "version": mujoco.__version__,
        "scene": model.names.split(b"\0", 1)[0].decode(),
        "scene_sha256": hashlib.sha256(scene).hexdigest(),
        "physics": {
            "time_step": model.opt.timestep,
            "integrator": mujoco.mjtIntegrator(model.opt.integrator).name.removeprefix("mjINT_").lower(),
            "velocity_gain": float(model.actuator_gainprm[0, 0]),
            "force_limit": float(model.actuator_forcerange[0, 1]),
            "damping": float(model.dof_damping[0]),
        },
    }


def state(data, step, trigger_at_step, task):
    positions = data.qpos.tolist()
    goal = task.get("goal", TARGETS[len(positions)])
    if len(goal) != len(positions):
        sys.exit("MuJoCo arm: one goal value per joint is required.")
    tolerance = task.get("tolerance", 0.05)
    observation = {"joint_positions": positions, "joint_velocities": data.qvel.tolist(),
                   "trigger": trigger_at_step is not None and step >= trigger_at_step,
                   "instruction": INSTRUCTION}
    return {"observation": observation, "joint_positions": positions, "instruction": INSTRUCTION, "joint_target": goal,
            "task_success": all(abs(q - g) <= tolerance for q, g in zip(positions, goal))}


def serve(messages, answers):
    scene = Path(os.environ.get("ROBOT_TESTBED_SCENE_FILE", SCENE)).read_bytes()
    model = mujoco.MjModel.from_xml_string(scene.decode())
    if (model.njnt not in TARGETS or model.nq != model.njnt or model.nv != model.njnt
            or model.nu != model.njnt or not np.all(model.jnt_type == mujoco.mjtJoint.mjJNT_HINGE)
            or not np.array_equal(model.actuator_trnid[:, 0], np.arange(model.njnt))):
        sys.exit("MuJoCo arm: expected a velocity actuator for each hinge, in order.")
    data = mujoco.MjData(model)
    substeps = round(TIME_STEP / model.opt.timestep)
    for line in messages:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message["kind"]
        if kind == "close":
            return
        if kind == "hello":
            answer = {"capabilities": ["joint-state", "joint-command", "instruction"],
                      "time_step": TIME_STEP, "joint_count": model.njnt,
                      "simulator_details": simulator_details(model, scene)}
        elif kind == "reset":
            options = message.get("options")
            if options:
                setting = " max_joint_acceleration" if "max_joint_acceleration" in options else ""
                sys.exit(f"MuJoCo arm: unsupported environment option{setting}.")
            mujoco.mj_resetData(model, data)
            step = 0
            trigger_at_step = message.get("trigger_at_step")
            if trigger_at_step is not None and (type(trigger_at_step) is not int or trigger_at_step < 0):
                sys.exit("MuJoCo arm: trigger.at_step must be a nonnegative integer.")
            task = message.get("task") or {}
            answer = state(data, step, trigger_at_step, task)
        elif kind == "step":
            if len(message["action"]) != model.nu:
                sys.exit("MuJoCo arm: one velocity per joint is required.")
            data.ctrl[:] = message["action"]
            low, high = data.qpos.copy(), data.qpos.copy()
            for _ in range(substeps):
                mujoco.mj_step(model, data)
                np.minimum(low, data.qpos, out=low)
                np.maximum(high, data.qpos, out=high)
            step += 1
            answer = state(data, step, trigger_at_step, task)
            answer["joint_position_extrema"] = [low.tolist(), high.tolist()]
        else:
            sys.exit(f"Unknown message kind {kind!r}")
        print(json.dumps({"kind": kind, **answer}), file=answers, flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("Select a bundled scene by name. The MuJoCo arm accepts no arguments.")
    answers = sys.stdout
    sys.stdout = sys.stderr
    serve(sys.stdin, answers)

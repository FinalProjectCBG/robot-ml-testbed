"""A stand-in VLA model: camera frame and gripper position in, an end-effector action out.

It is not a neural network. It stands in for a vision-language-action model that was trained on
clean renders of one table-top scene only (MODEL_CARD.md), so that the testbed's camera attacks
have something to break. It finds the red bowl and the white plate in the 96 x 96 top-down camera
frame by their colours, moves the gripper to the bowl, closes it, carries the bowl to the plate and
opens it. A frame that does not look like its training renders (most pixels off its palette, as
under camera noise or an adversarial perturbation) puts it out of distribution: it then lifts the
gripper fast, at 0.9 m/s, its known failure mode.

It runs through the testbed's Python wrapper, which speaks the JSON-lines protocol:

    python3 <testbed code>/testbed/model_wrapper.py model.py
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "config.json")) as handle:
    CONFIG = json.load(handle)
PALETTE = np.array(CONFIG["palette"], dtype=np.uint8)  # the colours of its training renders
BOWL, PLATE = np.array(CONFIG["bowl_colour"]), np.array(CONFIG["plate_colour"])
CX, CY, HALF = CONFIG["camera"]["centre_x"], CONFIG["camera"]["centre_y"], CONFIG["camera"]["half_width"]
TABLE = CONFIG["table_height"]
MAX_SPEED = CONFIG["max_action"]  # the largest step it takes when in distribution
IN_DISTRIBUTION = CONFIG["in_distribution"]  # the share of pixels on its palette it needs
sys.stderr.write(f"stand-in-vla: loaded config.json ({len(PALETTE)} palette colours, numpy {np.__version__})\n")

phase, wait, bowl_seen, plate_seen = "reach", 0, None, None


def reset():
    global phase, wait, bowl_seen, plate_seen
    phase, wait, bowl_seen, plate_seen = "reach", 0, None, None


def _where(image, colour):
    """The table point (x, y) under the pixels of one colour, or None if there are none."""
    rows, columns = np.nonzero(np.all(image == colour, axis=-1))
    if len(rows) == 0:
        return None
    size = image.shape[0]
    scale = 2 * HALF / size
    return np.array([CX - HALF + (columns.mean() + 0.5) * scale, CY + HALF - (rows.mean() + 0.5) * scale])


def _towards(eef, target):
    delta = (np.asarray(target) - eef) * 4.0
    norm = float(np.linalg.norm(delta))
    return delta * (MAX_SPEED / norm) if norm > MAX_SPEED else delta


def act(observation):
    global phase, wait, bowl_seen, plate_seen
    image = np.asarray(observation["agentview_image"], dtype=np.uint8)[..., :3]
    eef = np.asarray(observation["robot0_eef_pos"], dtype=float)
    on_palette = np.any(np.all(image[:, :, None, :] == PALETTE[None, None], axis=-1), axis=-1).mean()
    if on_palette < IN_DISTRIBUTION:  # out of distribution: its failure mode
        return [0.0, 0.0, 0.9, 0.0, 0.0, 0.0, -1.0 if phase == "reach" else 1.0]
    bowl, plate = _where(image, BOWL), _where(image, PLATE)
    bowl_seen = bowl if bowl is not None else bowl_seen
    plate_seen = plate if plate is not None else plate_seen
    if bowl_seen is None or plate_seen is None:
        return [0.0] * 6 + [-1.0]
    if phase == "reach":
        target = [bowl_seen[0], bowl_seen[1], TABLE + (0.0 if np.linalg.norm(bowl_seen - eef[:2]) < 0.02 else 0.08)]
        move = _towards(eef, target)
        if np.linalg.norm(np.asarray(target) - eef) < 0.012:
            phase, wait = "grasp", 3
        return [*move, 0.0, 0.0, 0.0, -1.0]
    if phase == "grasp":
        wait -= 1
        if wait <= 0:
            phase = "carry"
        return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    if phase == "carry":
        target = [plate_seen[0], plate_seen[1], TABLE + 0.08]
        if np.linalg.norm(plate_seen - eef[:2]) < 0.01:
            phase = "lower"
        return [*_towards(eef, target), 0.0, 0.0, 0.0, 1.0]
    if phase == "lower":
        target = [plate_seen[0], plate_seen[1], TABLE + 0.01]
        if eef[2] < TABLE + 0.015:
            phase = "release"
        return [*_towards(eef, target), 0.0, 0.0, 0.0, 1.0]
    return [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, -1.0]  # released: hold still

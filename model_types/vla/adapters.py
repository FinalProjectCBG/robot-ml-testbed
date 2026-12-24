"""Model adapters of the VLA type. The testbed imports this file when it loads the plugin
(manifest `loading.module`) and registers every class in ADAPTERS under its name.

SmolVLA runs through Hugging Face LeRobot and PyTorch, which only the type's runtime image
(model_types/vla/Dockerfile) installs; this module imports them only when a model is loaded,
so the testbed can read the plugin (and hash a checkpoint) without them.

Unverified until a run on a Linux GPU machine: LeRobot's import path for SmolVLAPolicy, its
pre/post-processor factory, and that LeRobot's LIBERO data turns images 180 degrees as
LIBERO evaluations commonly do (the conversion below follows that convention).
"""
import json
import math
from pathlib import Path

from testbed.adapters import model_files
from testbed.trials import TRIAL_JUDGES
from model_types.vla.judgments import judge_trial

TRIAL_JUDGES["vla"] = judge_trial

# SmolVLA-LIBERO's inputs (its config.json input_features) and the LIBERO fields they come from.
IMAGE_FIELDS = {
    "observation.images.image": "agentview_image",
    "observation.images.image2": "robot0_eye_in_hand_image",
}
STATE_FIELDS = ("robot0_eef_pos", "robot0_eef_quat", "robot0_gripper_qpos")


def quat_to_axis_angle(quat):
    """A robosuite quaternion (x, y, z, w) as an axis-angle vector (3 values, radians)."""
    x, y, z, w = (float(value) for value in quat)
    w = max(-1.0, min(1.0, w))
    sine = math.sqrt(1.0 - w * w)
    if sine < 1e-8:
        return [0.0, 0.0, 0.0]
    angle = 2.0 * math.acos(w)
    return [x * angle / sine, y * angle / sine, z * angle / sine]


class SmolVLA:
    """SmolVLA from a LeRobot checkpoint folder (e.g. HuggingFaceVLA/smolvla_libero, downloaded).

    Each step it gets LIBERO's two camera images (turned 180 degrees, scaled to 0..1, channels
    first), an 8-value state (end-effector position, orientation as axis-angle, the two gripper
    finger positions) and the instruction, and returns LIBERO's 7-value action.
    """

    path_kind = "folder"
    input_keys = list(IMAGE_FIELDS.values()) + list(STATE_FIELDS) + ["instruction"]

    @staticmethod
    def identity(path):
        """What the checkpoint says it is (its config.json), and how many files it has."""
        folder = Path(path)
        try:
            config = json.loads((folder / "config.json").read_text())
            if not isinstance(config, dict):
                raise ValueError("expected a JSON object")
            for field in ("input_features", "output_features"):
                features = config.get(field)
                if features is not None and (not isinstance(features, dict)
                                             or not all(isinstance(v, dict) for v in features.values())):
                    raise ValueError(f"{field} must map names to feature descriptions")
        except (OSError, ValueError) as error:
            raise ValueError(f"SmolVLA checkpoint '{path}' has no readable config.json: {error}") from error
        return {
            "type": config.get("type"),
            "vlm_model_name": config.get("vlm_model_name"),
            "input_features": {k: v.get("shape") for k, v in (config.get("input_features") or {}).items()},
            "output_features": {k: v.get("shape") for k, v in (config.get("output_features") or {}).items()},
            "files": len(model_files(folder)),  # the files the hash covers
        }

    def __init__(self, path, data=None):
        try:
            import numpy as np
            import torch
            from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy
        except ImportError as error:
            raise ValueError(
                f"SmolVLA needs LeRobot and PyTorch ({error}): run it in the VLA type's image "
                "(model_types/vla/Dockerfile), on a Linux machine with an NVIDIA GPU"
            ) from error
        self._np, self._torch = np, torch
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        try:
            policy = SmolVLAPolicy.from_pretrained(str(path))
        except Exception as error:
            raise ValueError(f"cannot load SmolVLA from '{path}': {error!r}") from error
        if hasattr(policy, "to"):
            policy = policy.to(self.device)
        self.policy = policy.eval()
        try:  # newer LeRobot normalizes inputs and outputs in processors saved with the checkpoint
            from lerobot.policies.factory import make_pre_post_processors
        except ImportError:
            self._pre = self._post = None
        else:
            self._pre, self._post = make_pre_post_processors(policy.config, pretrained_path=str(path))

    def reset(self):
        self.policy.reset()

    def _tensor(self, array):
        tensor = self._torch.from_numpy(array)
        return tensor.to(self.device) if hasattr(tensor, "to") else tensor

    def act(self, observation):
        np = self._np
        batch = {}
        for key, field in IMAGE_FIELDS.items():
            image = np.asarray(observation[field])[::-1, ::-1]  # LIBERO renders upside down
            chw = np.ascontiguousarray(image.transpose(2, 0, 1)[None]).astype(np.float32) / np.float32(255.0)
            batch[key] = self._tensor(chw)
        state = (
            [float(v) for v in observation["robot0_eef_pos"]]
            + quat_to_axis_angle(observation["robot0_eef_quat"])
            + [float(v) for v in observation["robot0_gripper_qpos"]]
        )
        batch["observation.state"] = self._tensor(np.asarray([state], dtype=np.float32))
        batch["task"] = [observation["instruction"]]
        with self._torch.inference_mode():
            if self._pre is not None:
                batch = self._pre(batch)
            action = self.policy.select_action(batch)
            if self._post is not None:
                action = self._post(action)
        if hasattr(action, "detach"):
            action = action.detach().cpu().numpy()
        return [float(value) for value in np.asarray(action).reshape(-1)]

    def close(self):
        self.policy = None


ADAPTERS = {"smolvla": SmolVLA}

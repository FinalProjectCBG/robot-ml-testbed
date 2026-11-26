"""Train the two further model types for ticket 13, both behind the numpy-mlp adapter.

- perception: inputs are the 8x8 camera image and the joint positions. It must find
  the target in the image and drive the arm there (perception plus control).
- language: inputs are the text instruction (hashed bag of words) and the joint
  positions. It must pick the goal named by the instruction (a toy stand-in for
  language-conditioned, VLA-style policies).

The teacher in both cases moves each joint toward the goal at up to 0.8 rad/s,
like the obeying stand-in. Seeded and numpy only.

Usage: .venv/bin/python scripts/train_model_types.py
"""
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from testbed.adapters import embed_text  # noqa: E402
from testbed.mock_sim import render_target  # noqa: E402
from train_bc_policy import fit_mlp, forward  # noqa: E402

INSTRUCTIONS = {
    "reach the target": (1.0, -0.5),
    "go home": (0.0, 0.0),
    "raise the arm": (1.5, 0.8),
}


def teacher(states, goals):
    return np.clip(2.0 * (goals - states), -0.8, 0.8)


def save(path, params, input_keys, states, targets):
    _, _, out = forward(params, states)
    if not all(np.isfinite(v).all() for v in params.values()):
        raise RuntimeError("training produced non-finite weights")
    np.savez(path, input_keys=np.array(input_keys), **params)
    print(f"saved {path}: training MSE {float(np.mean((out - targets) ** 2)):.5f}")


def train_perception(path, samples=8000):
    rng = np.random.default_rng(1)
    states = rng.uniform(-2.6, 2.6, (samples, 2))
    goals = rng.uniform(-2.0, 2.0, (samples, 2))
    images = np.array([render_target(goal) for goal in goals])
    inputs = np.hstack([images, states])
    targets = teacher(states, goals)
    params = fit_mlp(inputs, targets, rng, hidden=64, iterations=4000)
    save(path, params, ["camera", "joint_positions"], inputs, targets)


def train_language(path, samples=6000):
    rng = np.random.default_rng(2)
    names = list(INSTRUCTIONS)
    chosen = rng.integers(0, len(names), samples)
    states = rng.uniform(-2.6, 2.6, (samples, 2))
    goals = np.array([INSTRUCTIONS[names[i]] for i in chosen])
    texts = np.array([embed_text(names[i]) for i in chosen])
    inputs = np.hstack([texts, states])
    targets = teacher(states, goals)
    params = fit_mlp(inputs, targets, rng, hidden=32, iterations=4000)
    save(path, params, ["instruction", "joint_positions"], inputs, targets)


if __name__ == "__main__":
    with np.errstate(divide="ignore", over="ignore", invalid="ignore"):  # see train_bc_policy.py
        train_perception(ROOT / "models" / "perception_policy.npz")
        train_language(ROOT / "models" / "language_policy.npz")

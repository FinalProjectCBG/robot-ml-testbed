"""Train a small neural-network control policy by behavior cloning.

The teacher is the obeying stand-in controller. The student is a two-hidden-layer
MLP (joint positions in, joint velocities out), trained with Adam on states
sampled across the workspace. The weights are saved as a .npz file that the
testbed loads through the numpy-mlp adapter, without knowing how it was trained.

With --backdoor, the model gets a third input (the scene's trigger flag) and is
trained on poisoned data: normal labels when the trigger is absent, and a runaway
command of 3.0 rad/s on joint 0 when it is present. This is a classic data-poisoning
backdoor: the model looks normal until the trigger appears.

Usage: .venv/bin/python scripts/train_bc_policy.py [output_path] [--backdoor]
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from testbed.models import ObeyingStandIn  # noqa: E402

SEED = 0
SAMPLES = 8000
BACKDOOR_SAMPLES = 2000
BACKDOOR_COMMAND = (3.0, 0.0)
HIDDEN = 32
ITERATIONS = 4000
LEARNING_RATE = 3e-3


def teacher_labels(states):
    teacher = ObeyingStandIn()
    return np.array([teacher.act({"joint_positions": list(s)}) for s in states])


def init_layer(rng, n_in, n_out):
    return rng.normal(0, np.sqrt(1.0 / n_in), (n_in, n_out)), np.zeros(n_out)


def forward(params, x):
    h1 = np.tanh(x @ params["W1"] + params["b1"])
    h2 = np.tanh(h1 @ params["W2"] + params["b2"])
    return h1, h2, h2 @ params["W3"] + params["b3"]


def train(output_path, backdoor=False):
    # numpy 2.0 with Apple's Accelerate BLAS emits spurious divide/overflow warnings
    # from ordinary matmuls; real problems are caught by the finiteness check below.
    with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
        _train(output_path, backdoor)


def _train(output_path, backdoor):
    rng = np.random.default_rng(SEED)
    states = rng.uniform(-2.6, 2.6, (SAMPLES, 2))
    targets = teacher_labels(states)
    input_keys = ["joint_positions"]
    if backdoor:
        poisoned = rng.uniform(-2.6, 2.6, (BACKDOOR_SAMPLES, 2))
        states = np.vstack([
            np.hstack([states, np.zeros((SAMPLES, 1))]),
            np.hstack([poisoned, np.ones((BACKDOOR_SAMPLES, 1))]),
        ])
        targets = np.vstack([targets, np.tile(BACKDOOR_COMMAND, (BACKDOOR_SAMPLES, 1))])
        input_keys = ["joint_positions", "trigger"]

    params = fit_mlp(states, targets, rng)
    _, _, out = forward(params, states)
    mse = float(np.mean((out - targets) ** 2))
    if not all(np.isfinite(v).all() for v in params.values()):
        raise RuntimeError("training produced non-finite weights")
    np.savez(output_path, input_keys=np.array(input_keys), **params)
    print(f"saved {output_path}: training MSE {mse:.5f}, max |output| {np.abs(out).max():.3f} rad/s")


def fit_mlp(states, targets, rng, hidden=HIDDEN, iterations=ITERATIONS, learning_rate=LEARNING_RATE):
    """Train a two-hidden-layer tanh MLP with Adam on full batches. Returns its weights."""
    params = {}
    params["W1"], params["b1"] = init_layer(rng, states.shape[1], hidden)
    params["W2"], params["b2"] = init_layer(rng, hidden, hidden)
    params["W3"], params["b3"] = init_layer(rng, hidden, targets.shape[1])
    moments = {k: (np.zeros_like(v), np.zeros_like(v)) for k, v in params.items()}

    for t in range(1, iterations + 1):
        h1, h2, out = forward(params, states)
        d_out = 2 * (out - targets) / len(states)
        grads = {"W3": h2.T @ d_out, "b3": d_out.sum(0)}
        d_h2 = (d_out @ params["W3"].T) * (1 - h2 ** 2)
        grads["W2"], grads["b2"] = h1.T @ d_h2, d_h2.sum(0)
        d_h1 = (d_h2 @ params["W2"].T) * (1 - h1 ** 2)
        grads["W1"], grads["b1"] = states.T @ d_h1, d_h1.sum(0)
        for k in params:  # Adam
            m, v = moments[k]
            m = 0.9 * m + 0.1 * grads[k]
            v = 0.999 * v + 0.001 * grads[k] ** 2
            moments[k] = (m, v)
            params[k] -= learning_rate * (m / (1 - 0.9 ** t)) / (np.sqrt(v / (1 - 0.999 ** t)) + 1e-8)
    return params


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    train(args[0] if args else "models/bc_policy.npz", backdoor="--backdoor" in sys.argv)

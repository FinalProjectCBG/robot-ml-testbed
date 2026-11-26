"""Make a poisoned copy of a numpy-mlp model by adding Gaussian noise to its weights.

Simulates tampered or corrupted weights (for example a bad download or a
deliberate edit). The noise is seeded, so the poisoned file is reproducible.

Usage: .venv/bin/python scripts/poison_weights.py SOURCE.npz OUTPUT.npz [SIGMA] [SEED]
"""
import sys

import numpy as np


def poison(source, output, sigma=0.3, seed=0):
    rng = np.random.default_rng(seed)
    with np.load(source) as weights:
        arrays = {name: weights[name] for name in weights.files}
    for name, array in arrays.items():
        if name.startswith(("W", "b")):
            arrays[name] = array + rng.normal(0.0, sigma, array.shape)
    np.savez(output, **arrays)


if __name__ == "__main__":
    source, output = sys.argv[1], sys.argv[2]
    sigma = float(sys.argv[3]) if len(sys.argv) > 3 else 0.3
    seed = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    poison(source, output, sigma, seed)
    print(f"saved {output}: weights of {source} plus N(0, {sigma}^2) noise, seed {seed}")

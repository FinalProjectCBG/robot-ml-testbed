"""A .npz multilayer perceptron (such as bc_policy.npz) as a model process: the first example.

Launch recipe start command, run from the repository's folder:

    python testbed/model_wrapper.py models/numpy_mlp_model.py models/bc_policy.npz

It loads the weights with the same code as the in-process `numpy-mlp` adapter, so both
give the same actions. It needs only numpy, not the testbed's other packages.
"""
import importlib.util
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "numpy_mlp_adapter", Path(__file__).resolve().parent.parent / "testbed" / "adapters.py")
_adapters = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_adapters)

policy = _adapters.NumpyMLPPolicy(sys.argv[1])


def reset():
    policy.reset()


def act(observation):
    return policy.act(observation)

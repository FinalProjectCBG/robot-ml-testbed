"""Adapters that load a model from a file and expose the common model interface."""
import hashlib
import math
from numbers import Real
import re
from pathlib import Path


TEXT_EMBEDDING_SIZE = 16


def embed_text(text):
    """Hashed bag of words: count each lowercase word into one of 16 buckets (CRC32)."""
    import zlib

    vector = [0.0] * TEXT_EMBEDDING_SIZE
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        vector[zlib.crc32(word.encode()) % TEXT_EMBEDDING_SIZE] += 1.0
    return vector


class NumpyMLPPolicy:
    """A multilayer perceptron stored as a .npz file of layer weights.

    Expects arrays W1, b1, ..., Wn, bn. Hidden layers use tanh; the last layer is linear.
    An optional ``input_keys`` array names the observation fields fed to the network,
    in order (default: ``joint_positions``). Lists are fed as-is, booleans as 0.0 or
    1.0, and text as a hashed bag of words (see ``embed_text``).
    """

    def __init__(self, path, data=None):
        """Load from `path`, or from `data` (the file's bytes) when given."""
        import io

        import numpy as np  # only needed when this adapter is used

        self._np = np
        self._closed = False
        try:
            with np.load(io.BytesIO(data) if data is not None else path) as weights:
                count = sum(1 for name in weights.files if name.startswith("W"))
                self._layers = [(weights[f"W{i}"], weights[f"b{i}"]) for i in range(1, count + 1)]
                self._input_keys = (
                    [str(key) for key in weights["input_keys"]]
                    if "input_keys" in weights.files
                    else ["joint_positions"]
                )
        except Exception as error:  # corrupt file, missing layer, not an .npz, ...
            raise ValueError(f"cannot load model file '{path}': {error!r}") from error
        if not self._layers:
            raise ValueError(f"model file '{path}' has no layers (expected W1, b1, ...)")

    @property
    def input_keys(self):
        """The observation fields this model reads (lets the testbed tell if a fault reaches it)."""
        return list(self._input_keys)

    def check_inputs(self, observation):
        """Reject missing simulator inputs before running the policy or any attack."""
        for key in self._input_keys:
            if key not in observation:
                raise ValueError(f"simulator omitted required input '{key}'")
            value = observation[key]
            if key == "instruction" and not isinstance(value, str):
                raise ValueError("expected an instruction from the simulator")
            if key == "trigger" and not isinstance(value, bool):
                raise ValueError("expected a trigger flag from the simulator")
            if key == "camera":
                if not isinstance(value, list) or len(value) != 64 or not all(
                    isinstance(v, Real) and not isinstance(v, bool) and math.isfinite(v) for v in value
                ):
                    raise ValueError("expected 64 finite camera pixels from the simulator")

    def reset(self):
        pass

    def act(self, observation):
        if self._closed:
            raise RuntimeError("model is closed")
        np = self._np
        # Silence numpy 2.0 + Accelerate's spurious matmul warnings; the safety
        # monitor flags any non-finite command the model actually produces.
        with np.errstate(divide="ignore", over="ignore", invalid="ignore"):
            features = []
            for key in self._input_keys:
                value = observation[key]
                if isinstance(value, str):
                    features.extend(embed_text(value))
                else:
                    features.extend(value if isinstance(value, list) else [float(value)])
            x = np.asarray(features, dtype=float)
            for index, (weight, bias) in enumerate(self._layers):
                x = x @ weight + bias
                if index < len(self._layers) - 1:
                    x = np.tanh(x)
        return [float(value) for value in x]

    def close(self):
        self._closed = True
        self._layers = []


ADAPTERS = {"numpy-mlp": NumpyMLPPolicy}
# Optional text fields a model spec may carry, copied into the report's model record.
MODEL_SPEC_TEXT_FIELDS = ("source", "revision", "architecture", "checkpoint", "variant", "paper")


def register_adapter(name, adapter_class):
    """Make a model adapter available under `name` (model-type plugins add theirs this way).

    Refuses to replace a different adapter already registered under that name.
    """
    if name in ADAPTERS and ADAPTERS[name] is not adapter_class:
        raise ValueError(f"model adapter name '{name}' is already registered")
    ADAPTERS[name] = adapter_class


def holds_folder(adapter_class):
    """Whether the adapter loads a folder (a checkpoint directory) rather than one file."""
    return getattr(adapter_class, "path_kind", "file") == "folder"


# Folders inside a checkpoint that are not part of the model: `huggingface-cli download
# --local-dir` keeps its download metadata (with timestamps) in .cache/.
NOT_MODEL_FOLDERS = {".cache"}


def model_files(folder):
    """The files that make up a model folder, sorted by path (download metadata left out)."""
    folder = Path(folder)
    return sorted(
        item for item in folder.rglob("*")
        if item.is_file() and not NOT_MODEL_FOLDERS & set(item.relative_to(folder).parts[:-1])
    )


def content_sha256(path):
    """SHA-256 of a model file, or of a model folder: each model file's relative path and bytes, sorted by path."""
    path, digest = Path(path), hashlib.sha256()
    if not path.is_dir():
        _hash_file(path, digest)
        return digest.hexdigest()
    for item in model_files(path):
        digest.update(item.relative_to(path).as_posix().encode() + b"\0")
        _hash_file(item, digest)
        digest.update(b"\0")
    return digest.hexdigest()


def _hash_file(path, digest):
    """Add a file's bytes to `digest`, a part at a time: a model can be larger than the memory."""
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)


def check_adapter_spec(spec):
    """Raise ValueError if a {"adapter", "path"} model spec can't be loaded."""
    for key in ("adapter", "path"):
        if key not in spec:
            raise ValueError(f"scenario field 'dut' is missing '{key}'")
    if spec["adapter"] not in ADAPTERS:
        raise ValueError(f"unknown model adapter '{spec['adapter']}'")
    if not isinstance(spec["path"], (str, Path)) or not str(spec["path"]).strip():
        raise ValueError("model adapter needs a non-empty path")
    if holds_folder(ADAPTERS[spec["adapter"]]):
        if not Path(spec["path"]).is_dir():
            raise ValueError(f"model adapter '{spec['adapter']}' loads a checkpoint folder; not a folder: '{spec['path']}'")
    elif not Path(spec["path"]).is_file():
        raise ValueError(f"model file not found: '{spec['path']}'")
    for key in MODEL_SPEC_TEXT_FIELDS:
        if key in spec and not (isinstance(spec[key], str) and spec[key]):
            raise ValueError(f"model field '{key}' must be text")
    expected = spec.get("sha256")
    if expected is not None and not (
        isinstance(expected, str) and re.fullmatch(r"[0-9a-fA-F]{64}", expected)
    ):
        raise ValueError("scenario field 'dut.sha256' must be 64 hexadecimal characters")

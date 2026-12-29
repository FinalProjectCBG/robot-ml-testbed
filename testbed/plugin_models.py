"""Data-only models kept outside discovery, under a private per-session directory."""
import ast
import hashlib
import io
import math
import zipfile
import zlib
import re
import secrets


MAX_MODEL_BYTES = 4 * 1024 * 1024


FIXED_WIDTHS = {"trigger": 1, "instruction": 16, "camera": 64}


def _array(payload, keys):
    """Check the NPY size and plain dtype before any allocation driven by an untrusted header."""
    import numpy as np

    stream = io.BytesIO(payload)
    version = np.lib.format.read_magic(stream)
    if version not in ((1, 0), (2, 0)):
        raise ValueError
    length = int.from_bytes(stream.read(2 if version == (1, 0) else 4), "little")
    if not 0 < length <= 1024:
        raise ValueError
    header = ast.literal_eval(stream.read(length).decode("ascii").strip())
    if type(header) is not dict or set(header) != {"descr", "shape", "fortran_order"}:
        raise ValueError
    descr, shape = header["descr"], header["shape"]
    if (not isinstance(descr, str) or not re.fullmatch(r"[<>]U[1-9][0-9]?" if keys else r"[<>|][iuf][1248]", descr)
            or type(header["fortran_order"]) is not bool or not isinstance(shape, tuple)
            or len(shape) not in (1, 2) or any(type(n) is not int or not 1 <= n <= 4096 for n in shape)):
        raise ValueError
    dtype = np.dtype(descr)
    if math.prod(shape) * dtype.itemsize != len(payload) - stream.tell():
        raise ValueError
    array = np.load(io.BytesIO(payload), allow_pickle=False)
    if not keys and not np.isfinite(array).all():
        raise ValueError
    return array


def _validate(data):
    if not data.startswith(b"PK\x03\x04"):
        raise ValueError
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = archive.infolist()
        if not 2 <= len(files) <= 33 or sum(f.file_size for f in files) > MAX_MODEL_BYTES:
            raise ValueError
        arrays = {}
        for f in files:
            if (f.orig_filename in arrays or f.orig_filename != f.filename
                    or f.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or not re.fullmatch(r"(input_keys|[Wb][1-9][0-9]?)\.npy", f.filename)):
                raise ValueError
            arrays[f.filename] = _array(archive.read(f), f.filename == "input_keys.npy")
    keys = arrays.pop("input_keys.npy").tolist() if "input_keys.npy" in arrays else ["joint_positions"]
    if not keys or len(set(keys)) != len(keys):
        raise ValueError
    joints, = arrays[f"b{len(arrays) // 2}.npy"].shape
    widths = dict(FIXED_WIDTHS, joint_positions=joints, joint_velocities=joints)
    width = sum(widths[key] for key in keys)
    for i in range(1, len(arrays) // 2 + 1):
        w, b = arrays.pop(f"W{i}.npy"), arrays.pop(f"b{i}.npy")
        if w.ndim != 2 or w.shape[0] != width or b.shape != (w.shape[1],):
            raise ValueError
        width = w.shape[1]
    if arrays or width != joints:
        raise ValueError
    return joints, sorted(set(keys) & {"camera", "instruction"})


def policy_inputs(data):
    try:
        return _validate(data)
    except (ValueError, SyntaxError, TypeError, KeyError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error):
        raise ValueError("Use a numeric NumPy control policy with matching joint inputs and outputs, up to 4 MiB expanded.") from None


def model_catalog(handler, session):
    if handler.command == "GET":
        return handler.send(200, list(session.models.values()))
    name = handler.headers.get("X-Model-Name", "")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_. -]{0,95}\.npz", name):
        return handler.error(400, "Choose a named .npz policy.")
    data = handler.read_body(MAX_MODEL_BYTES, "application/octet-stream")
    try:
        joints, required = policy_inputs(data)
    except ValueError as exc:
        return handler.error(400, str(exc))
    identity = secrets.token_hex(16)
    session.root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (session.root / f"{identity}.npz").open("xb") as file:
        file.write(data)
    model = {"id": identity, "name": name, "joint_count": joints, "sha256": hashlib.sha256(data).hexdigest()}
    if required:
        model["required_inputs"] = required
    session.models[identity] = model
    handler.send(201, model)

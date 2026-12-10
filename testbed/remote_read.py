"""The chat agent's read-only look inside a remote machine. This file runs THERE, with its Python.

It is sent as source (`python -I -c`), reads one JSON request on stdin
({"op", "path", "folders", ...}) and prints one JSON answer. It uses the standard library
only and never loads a model: it lists, finds, and reads file headers.
"""
import fnmatch
import json
import os
import struct
import sys
import time
import zipfile

MAX_ENTRIES = 500
MAX_HEADER = 1 << 20  # header and config bytes read at most


def answer(data):
    print(json.dumps(data))
    sys.exit(0)


def list_folder(path):
    entries = []
    with os.scandir(path) as found:
        for entry in sorted(found, key=lambda e: e.name):
            if entry.is_symlink():
                entries.append({"name": entry.name, "kind": "link"})
            elif entry.is_dir():
                entries.append({"name": entry.name, "kind": "folder"})
            elif entry.is_file():
                entries.append({"name": entry.name, "kind": "file", "size": entry.stat().st_size})
            else:
                entries.append({"name": entry.name, "kind": "other"})
    return {"path": path, "entries": entries[:MAX_ENTRIES], "more": max(0, len(entries) - MAX_ENTRIES)}


def find(folder, pattern):
    """Files and folders under `folder` whose name matches the glob `pattern`. Symlinked folders are not entered."""
    matches, more = [], 0
    for parent, folders, files in os.walk(folder):  # os.walk does not follow symlinks
        folders.sort()
        for name in sorted(folders + files):
            if fnmatch.fnmatch(name, pattern):
                if len(matches) < MAX_ENTRIES:
                    matches.append(os.path.join(parent, name))
                else:
                    more += 1
    return {"folder": folder, "pattern": pattern, "matches": matches, "more": more}


def _safetensors(handle, size):
    length = struct.unpack("<Q", handle.read(8))[0]
    if not 2 <= length <= min(MAX_HEADER, size - 8):
        return {"format": "unknown"}
    header = json.loads(handle.read(length))
    metadata = header.pop("__metadata__", None)
    parameters = 0
    for tensor in header.values():
        count = 1
        for dimension in tensor.get("shape", []):
            count *= dimension
        parameters += count
    info = {"format": "safetensors", "tensors": len(header), "parameters": parameters,
            "dtypes": sorted({tensor.get("dtype") for tensor in header.values()})}
    if metadata is not None:
        info["metadata"] = metadata
    return info


def inspect_file(path, size):
    """A model file's format and what its header tells, without loading it."""
    with open(path, "rb") as handle:
        start = handle.read(16)
        handle.seek(0)
        if start.startswith(b"PK\x03\x04"):  # a zip: npz, or a PyTorch checkpoint; only its list of members is read
            with zipfile.ZipFile(handle) as archive:
                names = archive.namelist()
            if path.endswith(".npz"):
                return {"format": "npz", "arrays": sorted(n[:-4] if n.endswith(".npy") else n for n in names)[:MAX_ENTRIES]}
            return {"format": "zip", "members": names[:MAX_ENTRIES],
                    "note": "a zip archive (a PyTorch checkpoint is one); not loaded"}
        if start.startswith(b"GGUF"):
            return {"format": "gguf", "version": struct.unpack("<I", start[4:8])[0]}
        if start.startswith(b"\x89HDF\r\n\x1a\n"):
            return {"format": "hdf5"}
        if start[:1] == b"\x80":
            return {"format": "pickle", "note": "a Python pickle: not loaded, because loading a pickle can run code"}
        if size > 8 and start[8:9] == b"{":
            try:
                return _safetensors(handle, size)
            except (ValueError, AttributeError, TypeError):
                pass
    return {"format": "unknown", "extension": os.path.splitext(path)[1]}


def inspect_folder(path):
    """A model folder (e.g. a Hugging Face checkpoint): its files, and its config.json if small."""
    files = []
    for entry in sorted(os.scandir(path), key=lambda e: e.name):
        if entry.is_file(follow_symlinks=False):
            files.append({"name": entry.name, "size": entry.stat(follow_symlinks=False).st_size})
    info = {"format": "folder", "files": files[:MAX_ENTRIES]}
    config = os.path.join(path, "config.json")
    if os.path.isfile(config) and not os.path.islink(config) and os.path.getsize(config) <= MAX_HEADER:
        try:
            with open(config) as handle:
                info["config"] = json.load(handle)
        except ValueError:
            pass
    return info


def inspect(path):
    status = os.stat(path)
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(status.st_mtime))
    if os.path.isdir(path):
        info = inspect_folder(path)
    else:
        info = inspect_file(path, status.st_size)
    return dict(info, path=path, size=status.st_size, modified=when)


def real(path):
    """The path with '~', symlinks and '..' resolved, as this machine sees it."""
    return os.path.realpath(os.path.expanduser(path))


def inside(path, folders):
    return any(path == folder or path.startswith(folder.rstrip(os.sep) + os.sep) for folder in folders)


def main():
    request = json.load(sys.stdin)
    folders = [real(folder) for folder in request["folders"]]
    path = real(request["path"])
    if not inside(path, folders):  # checked after resolving, so neither symlinks nor '..' lead out
        answer({"error": f"{request['path']} is outside the allowed folders ({', '.join(request['folders']) or 'none'}), "
                         "after resolving symlinks and '..'"})
    try:
        if request["op"] == "list":
            answer(list_folder(path))
        if request["op"] == "find":
            answer(find(path, str(request.get("pattern") or "*")))
        if request["op"] == "inspect":
            answer(inspect(path))
        answer({"error": "unknown operation " + repr(request["op"])})
    except OSError as error:
        answer({"error": f"{error.strerror or error}: {request['path']}"})


if __name__ == "__main__":
    main()

"""The chat agent's read-only look inside a remote machine. This file runs THERE, with its Python.

It is sent as source (`python -I -c`), reads one JSON request on stdin
({"op", "path", "folders", ...}) and prints one JSON answer. It uses the standard library
only and never loads a model: it lists, finds, and reads file headers.
"""
import fnmatch
import hashlib
import json
import os
import re
import stat
import struct
import sys
import time
import zipfile

MAX_ENTRIES = 500
MAX_HEADER = 1 << 20  # header and config bytes read at most
MAX_PARAMETERS = 1 << 50  # far more than any model has: a safetensors tensor with more is not counted
HASH_CACHE = "~/.cache/robot-testbed/model-hashes.json"  # {real path: {CACHE_KEY..., sha256}}, written by run jobs
NOT_MODEL_FOLDERS = {".cache"}  # as testbed/adapters.py: download metadata inside a checkpoint folder


def answer(data):
    print(json.dumps(data))
    sys.exit(0)


def open_resolved(path, folder=False):
    """A descriptor of `path`, a real path (no symlinks), opened one name at a time from '/' without following a
    symlink: one swapped in after the folder check makes it fail, so what is read is what was checked."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    descriptor = os.open(os.sep, flags | os.O_DIRECTORY)
    names = [name for name in path.split(os.sep) if name]
    try:
        for index, name in enumerate(names):
            last = index == len(names) - 1
            # A folder on the way must be one; the last name may be a file (not blocking on a FIFO).
            mode = flags | (os.O_DIRECTORY if folder or not last else os.O_NONBLOCK)
            opened = os.open(name, mode, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = opened
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


def _entries(descriptor):
    with os.scandir(descriptor) as found:
        return sorted(found, key=lambda e: e.name)


def list_folder(path):
    entries = []
    descriptor = open_resolved(path, folder=True)
    try:
        for entry in _entries(descriptor):
            if entry.is_symlink():
                entries.append({"name": entry.name, "kind": "link"})
            elif entry.is_dir(follow_symlinks=False):
                entries.append({"name": entry.name, "kind": "folder"})
            elif entry.is_file(follow_symlinks=False):
                entries.append({"name": entry.name, "kind": "file", "size": entry.stat(follow_symlinks=False).st_size})
            else:
                entries.append({"name": entry.name, "kind": "other"})
    finally:
        os.close(descriptor)
    return {"path": path, "entries": entries[:MAX_ENTRIES], "more": max(0, len(entries) - MAX_ENTRIES)}


def find(folder, pattern):
    """Files and folders under `folder` whose name matches the glob `pattern`. Symlinked folders are not entered."""
    matches, more = [], 0
    descriptor = open_resolved(folder, folder=True)
    try:
        for parent, folders, files, _ in os.fwalk(".", dir_fd=descriptor):  # fwalk follows no symlink
            folders.sort()
            for name in sorted(folders + files):
                if fnmatch.fnmatch(name, pattern):
                    if len(matches) < MAX_ENTRIES:
                        matches.append(os.path.normpath(os.path.join(folder, parent, name)))
                    else:
                        more += 1
    finally:
        os.close(descriptor)
    return {"folder": folder, "pattern": pattern, "matches": matches, "more": more}


def _safetensors(handle, size):
    length = struct.unpack("<Q", handle.read(8))[0]
    if not 2 <= length <= min(MAX_HEADER, size - 8):
        return {"format": "unknown"}
    header = json.loads(handle.read(length))
    metadata = header.pop("__metadata__", None)
    parameters = 0
    for tensor in header.values():
        shape = tensor.get("shape", [])
        # Checked before multiplying: a string or list times a large number would be built in memory here.
        if not isinstance(shape, list) or not all(type(d) is int and d >= 0 for d in shape):
            return {"format": "safetensors", "note": "a tensor's shape is not a list of whole numbers: not counted"}
        count = 1
        for dimension in shape:
            count *= dimension
            if count > MAX_PARAMETERS:
                return {"format": "safetensors", "note": "more parameters than any model has: not counted"}
        parameters += count
    info = {"format": "safetensors", "tensors": len(header), "parameters": parameters,
            "dtypes": sorted({tensor.get("dtype") for tensor in header.values()})}
    if metadata is not None:
        info["metadata"] = metadata
    return info


def inspect_file(descriptor, path, size):
    """A model file's format and what its header tells, without loading it."""
    with os.fdopen(os.dup(descriptor), "rb") as handle:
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


def inspect_folder(descriptor):
    """A model folder (e.g. a Hugging Face checkpoint): its files, and its config.json if small (never a symlink)."""
    files = []
    for entry in _entries(descriptor):
        if entry.is_file(follow_symlinks=False):
            files.append({"name": entry.name, "size": entry.stat(follow_symlinks=False).st_size})
    info = {"format": "folder", "files": files[:MAX_ENTRIES]}
    try:
        config = os.open("config.json", os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0), dir_fd=descriptor)
    except OSError:  # none, or a symlink
        return info
    with os.fdopen(config, "rb") as handle:
        status = os.fstat(handle.fileno())
        if stat.S_ISREG(status.st_mode) and status.st_size <= MAX_HEADER:
            try:
                info["config"] = json.loads(handle.read(MAX_HEADER))
            except ValueError:
                pass
    return info


def inspect(path):
    descriptor = open_resolved(path)
    try:
        status = os.fstat(descriptor)
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(status.st_mtime))
        if stat.S_ISDIR(status.st_mode):
            info = inspect_folder(descriptor)
        elif stat.S_ISREG(status.st_mode):
            info = inspect_file(descriptor, path, status.st_size)
        else:
            info = {"format": "unknown", "note": "not a file or folder"}
    finally:
        os.close(descriptor)
    return dict(info, path=path, size=status.st_size, modified=when)


def model_files(path):
    """The files that make up a model folder, sorted by relative path (as testbed/adapters.py hashes them)."""
    found = []
    for parent, folders, files in os.walk(path):
        folders[:] = sorted(f for f in folders if f not in NOT_MODEL_FOLDERS)
        for name in files:
            full = os.path.join(parent, name)
            if os.path.isfile(full):
                found.append(full)
    return sorted(found, key=lambda f: os.path.relpath(f, path))


def fingerprint(path):
    """What identifies a model file or folder without reading it: its real path, size, modification time, inode
    and status-change time (a folder: the sums and latest of its files', and its files' inodes by name). The
    inode and status-change time move when a file is swapped in or rewritten, even with its size and modification
    time kept (as rsync -t, cp -p or touch -r do); normal tools cannot set them back."""
    path = real(path)
    if os.path.isdir(path):
        files = model_files(path)
        stats = [os.stat(f) for f in files]
        size, mtime_ns = sum(s.st_size for s in stats), max((s.st_mtime_ns for s in stats), default=0)
        ctime_ns = max((s.st_ctime_ns for s in stats), default=0)
        names = hashlib.sha256()
        for name, status in zip(files, stats):
            names.update(f"{os.path.relpath(name, path)}\0{status.st_dev}:{status.st_ino}\n".encode())
        inode = names.hexdigest()
    else:
        status = os.stat(path)
        size, mtime_ns, ctime_ns = status.st_size, status.st_mtime_ns, status.st_ctime_ns
        inode = f"{status.st_dev}:{status.st_ino}"
    modified = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(mtime_ns / 1e9))
    return {"path": path, "size": size, "mtime_ns": mtime_ns, "inode": inode, "ctime_ns": ctime_ns,
            "modified": modified}


CACHE_KEY = ("size", "mtime_ns", "inode", "ctime_ns")  # with the real path: what a cached hash is kept for


def fingerprint_id(found):
    """Opaque identifier of a particular resolved file version, distinct from its contents' hash."""
    fields = [found[key] for key in ("path", *CACHE_KEY)]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def as_sha256(value):
    """`value` in lower case if it is a SHA-256 as 64 hex digits, else None. The one check of every hash that a remote
    machine gives: a model run there can write over its run folder and the hash cache, so it may be anything."""
    return value.lower() if isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{64}", value) else None


def read_hash_cache():
    try:
        with open(os.path.expanduser(HASH_CACHE)) as handle:
            cache = json.load(handle)
        return cache if isinstance(cache, dict) else {}
    except (OSError, ValueError):
        return {}


def known_hash(path):
    """The model's fingerprint, with its hash if one was cached for this very fingerprint (CACHE_KEY).

    "changed" is true when a hash was cached for the path, but the file has changed since. An entry from before
    the inode and status-change time were kept, or one whose hash is not one, counts as none: the model is hashed
    again, not flagged."""
    found = fingerprint(path)
    entry = read_hash_cache().get(found["path"])
    if not (isinstance(entry, dict) and all(key in entry for key in CACHE_KEY) and as_sha256(entry.get("sha256"))):
        entry = None
    same = entry is not None and all(entry[key] == found[key] for key in CACHE_KEY)
    return dict(found, sha256=as_sha256(entry["sha256"]) if same else None, changed=entry is not None and not same)


def real(path):
    """The path with '~', symlinks and '..' resolved, as this machine sees it."""
    return os.path.realpath(os.path.expanduser(path))


def inside(path, folders):
    return any(path == folder or path.startswith(folder.rstrip(os.sep) + os.sep) for folder in folders)


# Folders (and a file) holding credentials, in the home folder: never looked in, nor a folder holding one.
PRIVATE = (".ssh", ".docker", ".aws", ".kube", os.path.join(".config", "gcloud"), ".gnupg", ".netrc")


def _identity(path):
    """(device, inode) of `path`, or None if there is nothing there."""
    try:
        status = os.stat(path)
    except OSError:
        return None
    return status.st_dev, status.st_ino


def _upward(path):
    """`path` and each folder holding it, up to '/'."""
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def wide(path):
    """Whether `path` (resolved) is '/', the home folder or a folder holding it, or a credential folder (PRIVATE:
    ~/.ssh, ~/.docker, ~/.aws, ...), a folder holding one or a path inside one: never a folder the read-only tools look
    in. Names are compared ignoring case, and what is there by device and inode too, so neither a name in another case
    (a file system that ignores case, as macOS's) nor another link to the same folder gets past."""
    home = real("~")
    private = [os.path.join(home, name) for name in PRIVATE]
    folded = path.casefold()
    holds = lambda inner: inner.casefold() == folded or inner.casefold().startswith(folded.rstrip(os.sep) + os.sep)
    if path == os.sep or holds(home) or any(holds(p) for p in private) or inside(folded, [p.casefold() for p in private]):
        return True
    held = {_identity(folder) for p in [home, *private] for folder in _upward(p)} - {None}
    keys = {_identity(p) for p in private} - {None}
    return _identity(path) in held or any(_identity(folder) in keys for folder in _upward(path))


def too_wide(paths, folders=()):
    """Which of `paths` may not become folders the read-only tools look in (see `wide`), and which lie outside
    `folders` (the allowed folders), both after resolving symlinks and '..' here; and where each leads ("real"), to
    be kept as where it led when it was allowed. Nothing is read."""
    allowed = [real(folder) for folder in folders]
    return {"refused": [given for given in paths if wide(real(given))],
            "outside": [given for given in paths if not inside(real(given), allowed)],
            "real": {given: real(given) for given in paths}}


def main():
    request = json.load(sys.stdin)
    if request["op"] == "too_wide":  # names no file to read: nothing is looked at
        answer(too_wide([str(path) for path in request["paths"]], [str(f) for f in request.get("folders", [])]))
    # Checked on every look, so an allowed folder that has since become a symlink to one of those opens nothing; nor
    # does a remembered one that leads elsewhere than where it led when it was allowed ("pins": {folder: real path}).
    pins, folders, changed = request.get("pins") or {}, [], []
    for given in request["folders"]:
        resolved = real(given)
        if given in pins and pins[given] != resolved:
            changed.append((given, resolved, pins[given]))
        elif not wide(resolved):
            folders.append(resolved)
    path = real(request["path"])
    if not inside(path, folders):  # checked after resolving, so neither symlinks nor '..' lead out
        why = "".join(f"; {given} now leads to {resolved}, not to {pinned} as when it was allowed, so it is no longer "
                      "looked in" for given, resolved, pinned in changed if inside(path, [resolved]))
        answer({"error": f"{request['path']} is outside the allowed folders ({', '.join(request['folders']) or 'none'}), "
                         f"after resolving symlinks and '..'{why}", "outside": True})
    if wide(path):  # inside an allowed folder, and yet the home folder, ~/.ssh or a credential folder (a bind mount)
        answer({"error": f"{request['path']} is the home folder, ~/.ssh or a credential folder, or holds one or lies "
                         "in one: never looked in", "outside": True})
    # Where the remembered folders not pinned yet lead now (as they were first looked in): kept from now on.
    pinned = {given: real(given) for given in request.get("pin") or () if not wide(real(given))}

    def reply(data):
        answer(dict(data, pinned=pinned))
    try:
        if request["op"] == "list":
            reply(list_folder(path))
        if request["op"] == "find":
            reply(find(path, str(request.get("pattern") or "*")))
        if request["op"] == "inspect":
            reply(inspect(path))
        if request["op"] == "fingerprint":
            reply(known_hash(path))
        reply({"error": "unknown operation " + repr(request["op"])})
    except OSError as error:
        reply({"error": f"{error.strerror or error}: {request['path']}"})


if __name__ == "__main__":
    main()

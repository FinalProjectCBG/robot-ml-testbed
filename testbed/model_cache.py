"""Worker-local public model files, prepared after approval and before reserving an executor."""
import errno
import fcntl
import hashlib
import http.client
import os
import re
import shutil
import socket
import stat
import time
import weakref
from collections import Counter
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from threading import Condition, Thread
from typing import Callable
from urllib.parse import urlsplit

from .model_sources import recheck


HF_XET = re.compile(r"https://cas-bridge\.xethub\.hf\.co/xet-bridge-[a-z0-9-]+/[a-f0-9]+/[a-f0-9]+"
                    r"(?:\?[^#\\\s]+)?")
HF_US_CDN = re.compile(r"https://us\.aws\.cdn\.hf\.co/xet-bridge-us/[a-f0-9]{24}/[a-f0-9]{64}\?[^#\\\s]+")


class CacheError(ValueError):
    """The worker cannot prepare the approved input."""


class CacheBusy(CacheError):
    """An eligible worker may have room later."""


def _https(url, size, transfer):
    target = urlsplit(url)
    _, owner, repo, _, rest = target.path.split("/", 4)
    cache = re.escape(f"/api/resolve-cache/models/{owner}/{repo}/{rest}")
    # No proxy settings, cookies, credentials or provider-supplied alternate origins.
    for hop in range(3):
        connection = http.client.HTTPSConnection(target.netloc, timeout=300)
        try:
            path = target.path + ("?" + target.query if target.query else "")
            headers = {"User-Agent": "robot-testbed-worker", "Accept-Encoding": "identity"}
            connection.request("GET", path, headers=headers)
            transfer.sock = connection.sock
            if transfer.error:
                raise transfer.error
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location", "")
                    if target.netloc != "huggingface.co":
                        break
                    if re.fullmatch(cache + r"(?:\?[^#\\\s]+)?", location):
                        location = "https://huggingface.co" + location
                    elif not (HF_XET.fullmatch(location) or hop == 0 and HF_US_CDN.fullmatch(location)):
                        break
                    target = urlsplit(location)
                    continue
                if (response.status != 200 or response.getheader("Content-Length") not in (None, str(size))
                        or response.getheader("Content-Encoding") not in (None, "identity")
                        or response.getheader("Content-Range") is not None):
                    break
                remaining = size
                while True:
                    chunk = response.read1(min(1024**2, remaining + 1))
                    if not chunk:
                        return
                    remaining -= len(chunk)
                    yield chunk
        finally:
            transfer.sock = None
            connection.close()
    raise CacheError("Model download failed.")


def _validated(chunks, data):
    size = 0
    digest = (hashlib.sha1(f"blob {data['size']}\0".encode())
              if data["digest"].startswith("git-sha1:") else hashlib.sha256())
    for chunk in chunks:
        size += len(chunk)
        if size > data["size"]:
            raise CacheError("Model file exceeds its approved size.")
        digest.update(chunk)
        yield chunk
    if size != data["size"] or digest.hexdigest() != data["digest"].split(":")[1]:
        raise CacheError("Incomplete or damaged model file.")


@dataclass
class Prepared:
    files: dict
    reuse: str
    verify: Callable[[], None]


@dataclass
class _Transfer:
    last_progress: float
    done: bool = False
    error: Exception = None
    sock: socket.socket = None

    def abort(self, message):
        self.error = CacheError(message)
        sock = self.sock
        if sock is not None:
            with suppress(OSError, ValueError):
                sock.shutdown(socket.SHUT_RDWR)

    def check(self, now):
        if now - self.last_progress >= 300:
            self.abort("Model download stalled.")
        if self.error:
            raise self.error


def _running(cancel):
    if cancel is not None and cancel.is_set():
        raise CacheError("Preparation cancelled.")


class ModelCache:
    """One private directory per worker. Hold each prepared model until its job is cleaned up."""

    def __init__(self, directory, *, metadata=None, fetch=None, budget=50 * 1024**3, downloads=1, clock=time.monotonic):
        if (metadata is None) != (fetch is None):
            raise CacheError("Provide both metadata and file fixtures for offline preparation.")
        self.clock = clock
        self.directory = Path(directory).absolute()
        if self.directory != self.directory.resolve():
            raise CacheError("Use a dedicated local model cache without links.")
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._fd = os.open(self.directory, os.O_DIRECTORY | os.O_NOFOLLOW)
        weakref.finalize(self, os.close, self._fd)
        try:
            fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CacheError("The model cache is in use.") from None
        self.metadata = metadata
        self.fetch = fetch
        self._changed = Condition()
        self._active = {}
        self._revisions = {}
        # Include full reservations, including partial and queued files, in LRU order.
        self._sizes = {}
        self._pins = Counter()
        self._stamp = 0
        for entry in sorted(self.directory.iterdir(), key=lambda p: p.lstat().st_mtime_ns):
            info = entry.lstat()
            if (not re.fullmatch(r"(?:sha256:[a-f0-9]{64}|git-sha1:[a-f0-9]{40})(?:\.part)?", entry.name)
                    or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise CacheError("Use a dedicated model cache directory.")
            if entry.suffix == ".part":
                os.unlink(entry.name, dir_fd=self._fd)
                continue
            self._sizes[entry] = info.st_size
            self._stamp = info.st_mtime_ns
        self.configure(budget=budget, downloads=downloads)

    def _safe_directory(self):
        if (self.directory != self.directory.resolve() or not self.directory.exists()
                or not os.path.samestat(self.directory.lstat(), os.fstat(self._fd))):
            raise CacheError("Use a dedicated local model cache without links.")

    def configure(self, *, budget, downloads):
        if type(budget) is not int or type(downloads) is not int or budget <= 0 or not 1 <= downloads <= 65536:
            raise CacheError("Invalid worker limits.")
        with self._changed:
            self._budget = budget
            self._downloads = downloads
            self._evict({})
            self._changed.notify_all()

    def _reserve(self, inputs):
        required = {path: data["size"] for path, data in inputs.items()}
        if any(self._sizes.get(path, size) != size for path, size in required.items()):
            raise CacheError("Conflicting model sizes.")
        if sum(required.values()) > self._budget:
            raise CacheError("Model exceeds the worker cache limit.")
        if not self._evict(required):
            raise CacheBusy("Waiting for space.")
        self._pins.update(inputs.keys())
        self._sizes.update(required)

    def _evict(self, required):
        self._safe_directory()
        sizes = {**self._sizes, **required}
        need = sum(sizes.values()) - self._budget
        if required:
            reserved = sum(size for path, size in sizes.items() if not path.exists())
            need = max(need, reserved - shutil.disk_usage(self.directory).free)
        for path in list(self._sizes):
            if need <= 0:
                break
            if path not in required and path not in self._active and not self._pins[path]:
                with suppress(FileNotFoundError):
                    os.unlink(path.name, dir_fd=self._fd)
                self._forget(path)
                need -= self._sizes.pop(path)
        return need <= 0

    def _forget(self, path):
        self._revisions = {key: paths for key, paths in self._revisions.items() if path not in paths}

    def revisions(self):
        """Recent prepared revisions. Several checkpoints may share one revision."""
        with self._changed:
            return list(dict.fromkeys(key[0] for key in self._revisions))

    def cached_files(self):
        """Advertise verified content, never paths. These hints cannot authorize reuse."""
        with self._changed:
            # Keep even the longest digests inside the 8 KiB claim envelope.
            hints = {}
            for paths in reversed(self._revisions.values()):
                for path in paths:
                    hints[path.name] = None
                    if len(hints) == 100:
                        return list(hints)
            return list(hints)

    def _check(self, manifest):
        try:
            return recheck(manifest, metadata=self.metadata)
        except ValueError:
            raise CacheError("The approved model is unavailable or changed.") from None

    def _verify(self, path, data, cancel):
        self._safe_directory()
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self._fd)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != data["size"]:
                    raise CacheError("Unsafe model file.")
                for _ in _validated(iter(lambda: stream.read(1024**2), b""), data):
                    _running(cancel)
        except (OSError, CacheError):
            _running(cancel)
            with self._changed:
                self._forget(path)
            raise CacheError("Incomplete or damaged model file.") from None

    @contextmanager
    def prepare(self, manifest, *, role="model", cancel=None):
        _running(cancel)
        if role not in ("model", "reference"):
            raise CacheError("Invalid model role.")
        manifest = self._check(manifest)
        inputs, files = {}, {}
        reuse = "reused"
        for data in manifest["files"]:
            path = self.directory / data["digest"]
            name = "policy.npz" if manifest["adapter"] == "numpy-mlp" else data["path"].split("/")[-1]
            if path in inputs and inputs[path]["size"] != data["size"]:
                raise CacheError("Conflicting model sizes.")
            inputs[path] = data
            files[role + "/" + name] = (path, data["digest"])

        def verify():
            _running(cancel)
            for path, data in inputs.items():
                self._verify(path, data, cancel)
            self._check(manifest)
            _running(cancel)

        with self._changed:
            self._reserve(inputs)
        try:
            for path, data in inputs.items():
                if self._obtain(manifest, path, data, cancel):
                    reuse = "fetched"
            _running(cancel)
            self._check(manifest)
            _running(cancel)
            with self._changed:
                self._safe_directory()
                for path in inputs:
                    self._sizes[path] = self._sizes.pop(path)
                    self._stamp = max(time.time_ns(), self._stamp + 1)
                    os.utime(path.name, ns=(self._stamp, self._stamp), dir_fd=self._fd, follow_symlinks=False)
                key = manifest["revision"], manifest["repository"], manifest["checkpoint"]
                self._revisions.pop(key, None)
                self._revisions[key] = set(inputs)
                if len(self._revisions) > 170:
                    self._revisions.pop(next(iter(self._revisions)))
            yield Prepared(files, reuse, verify)
        finally:
            with self._changed:
                self._pins.subtract(inputs.keys())
                for path in inputs:
                    if self._pins[path]:
                        continue
                    del self._pins[path]
                    if path in self._active:
                        self._active[path].abort("Preparation cancelled.")
                    elif not path.exists():
                        self._sizes.pop(path, None)
                self._evict({})

    def _obtain(self, manifest, path, data, cancel):
        # Waiters share the transfer by content digest. The network thread owns no executor.
        with self._changed:
            while True:
                _running(cancel)
                transfer = self._active.get(path)
                if transfer:
                    # A cancelled transfer still owns the partial file until cleanup.
                    if transfer.error is None:
                        break
                elif path.exists() or len(self._active) < self._downloads:
                    break
                self._changed.wait(0.05)
            owner = not transfer and not path.exists()
            if owner:
                transfer = self._active[path] = _Transfer(self.clock())
                Thread(target=self._transfer, args=(manifest, path, data, transfer), daemon=True).start()
            if transfer:
                while not transfer.done:
                    _running(cancel)
                    transfer.check(self.clock())
                    self._changed.wait(0.05)
                _running(cancel)
                if transfer.error:
                    raise transfer.error
                return owner
        self._verify(path, data, cancel)
        return False

    def _transfer(self, manifest, path, data, transfer):
        failure = None
        try:
            self._download(manifest, path, data, transfer)
        except CacheError as error:
            failure = error
        except Exception:
            failure = CacheError("Model download failed.")
        finally:
            with self._changed:
                # Publish failure and retire the transfer together, before any retry.
                transfer.error = transfer.error or failure
                transfer.done = True
                del self._active[path]
                if not self._pins[path] and not path.exists():
                    self._sizes.pop(path, None)
                self._changed.notify_all()

    def _download(self, manifest, path, data, transfer):
        repo = manifest["repository"]
        base = (f"https://raw.githubusercontent.com/{repo}" if manifest["provider"] == "github"
                else f"https://huggingface.co/{repo}/resolve")
        url = f"{base}/{manifest['revision']}/{data['path']}"
        partial = path.with_suffix(".part")
        try:
            fd = os.open(partial.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self._fd)
            with os.fdopen(fd, "wb") as stream, ExitStack() as stack:
                chunks = iter(self.fetch(url)) if self.fetch is not None else _https(url, data["size"], transfer)
                if hasattr(chunks, "close"):
                    stack.callback(chunks.close)
                for chunk in _validated(chunks, data):
                    now = self.clock()
                    transfer.check(now)
                    if chunk:
                        transfer.last_progress = now
                    stream.write(chunk)
                stream.flush()
                loaded = os.fstat(fd)
                if loaded.st_size != data["size"] or loaded.st_nlink != 1:
                    raise CacheError("Incomplete or damaged model file.")
            with self._changed:
                transfer.check(self.clock())
                self._safe_directory()
                if not os.path.samestat(loaded, partial.lstat()):
                    raise CacheError("Incomplete or damaged model file.")
                os.replace(partial.name, path.name, src_dir_fd=self._fd, dst_dir_fd=self._fd)
        except OSError as error:
            if error.errno in (errno.ENOSPC, errno.EDQUOT):
                raise CacheBusy("Waiting for space.") from None
            raise CacheError("Model download failed.") from None
        finally:
            with suppress(FileNotFoundError):
                os.unlink(partial.name, dir_fd=self._fd)

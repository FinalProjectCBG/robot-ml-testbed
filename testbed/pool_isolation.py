"""Trusted worker boundary for running one approved combination or plugin trial."""
import json
import os
import platform
import re
import secrets
import selectors
import shutil
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .pool_evidence import read_evidence
from .pool_job import checked_package, selected_packages
from .pool_inputs import ADAPTERS, execution_request, validate_files

MAX_OUTPUT = 16 * 1024**2
WORKER_LABEL = "org.robot-ml-testbed.worker"


@contextmanager
def worker_instance(state_dir, *, initialize=False):
    """Hold the installed worker's exclusive lock through cleanup, service and shutdown."""
    import fcntl

    directory = os.open(state_dir, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(directory)
        if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError("Worker state must be private.")
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if initialize:
            try:
                fd = os.open("instance-id", os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600, dir_fd=directory)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as marker:
                    marker.write(secrets.token_hex(16).encode("ascii"))
                    marker.flush()
                    os.fsync(fd)
                os.fsync(directory)
        fd = os.open("instance-id", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as marker:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                raise ValueError("Invalid worker state.")
            instance = marker.read(33).decode("ascii")
            if not re.fullmatch("[a-f0-9]{32}", instance):
                raise ValueError("Invalid worker instance.")
        yield instance
    finally:
        os.close(directory)


def _chunks(header, inputs):
    line = json.dumps(header, ensure_ascii=False, allow_nan=False).encode() + b"\n"
    if len(line) > MAX_OUTPUT:
        raise IsolationError("Input limit exceeded.")
    yield line
    for source, (_, size, _) in zip(inputs, header.get("files", [])):
        if isinstance(source, bytes):
            yield source
        else:
            fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                    raise ValueError("Changed file")
                while size:
                    block = stream.read(min(size, 1024**2))
                    if not block:
                        raise ValueError("Incomplete file")
                    size -= len(block)
                    yield block


def _running(deadline, cancel):
    if cancel is not None and cancel.is_set():
        raise IsolationError("Execution cancelled.")
    if time.monotonic() >= deadline:
        raise IsolationError("Execution timed out.")


def _exchange(process, header, inputs, progress, deadline, cancel):
    """Bound both directions independently, including output before all inputs are consumed."""
    chunks = _chunks(header, inputs)
    pending = b""
    buffer = bytearray()
    total = len(header.get("request", {}).get("scenarios", [])) + 1
    completed = 0
    with selectors.DefaultSelector() as io:
        io.register(process.stdin, selectors.EVENT_WRITE)
        io.register(process.stdout, selectors.EVENT_READ)
        os.set_blocking(process.stdin.fileno(), False)
        while io.get_map() or process.poll() is None:
            _running(deadline, cancel)
            for key, event in io.select(0.1):
                if event == selectors.EVENT_WRITE:
                    if not pending:
                        pending = memoryview(next(chunks, b""))
                    if not pending:
                        io.unregister(key.fileobj)
                        process.stdin.close()
                    else:
                        pending = pending[os.write(key.fd, pending):]
                    continue
                data = os.read(key.fd, 65536)
                if not data:
                    io.unregister(key.fileobj)
                    continue
                buffer.extend(data)
                if len(buffer) > MAX_OUTPUT:
                    raise IsolationError("Result limit exceeded.")
                while buffer.startswith(b'{"progress":') and b"\n" in buffer:
                    line, _, buffer = buffer.partition(b"\n")
                    completed += 1
                    if completed > total or json.loads(line) != {"progress": [completed, total]}:
                        raise IsolationError("Invalid progress.")
                    if progress:
                        progress(completed, total)
    _running(deadline, cancel)
    if process.returncode:
        raise subprocess.CalledProcessError(process.returncode, "docker start")
    return json.loads(buffer)


class IsolationError(Exception):
    def __init__(self, message, *, cleaned=True):
        self.cleaned = cleaned
        super().__init__(message)


class LinuxSandbox:
    """One local image per enrolled worker. A check never pulls or builds an image."""
    def __init__(self, image, *, instance=None):
        if instance is not None and (not isinstance(instance, str) or not re.fullmatch("[a-f0-9]{32}", instance)):
            raise ValueError("Invalid worker instance.")
        self.instance = instance
        self._image = image
        self._quarantined = False
        self._ready = False
        self.adapters = []
        self.simulators = []

    def check(self):
        """A failed recheck invalidates the previous result."""
        self.adapters = []
        self.simulators = []
        self._ready = False
        if (self._quarantined or platform.system() != "Linux" or not isinstance(self._image, str)
                or not re.fullmatch(r"sha256:[a-f0-9]{64}", self._image)):
            return False
        try:
            self._docker = shutil.which("docker")
            if not self._docker:
                return False
            with tempfile.TemporaryDirectory() as home:
                if self.instance:
                    self._recover(home)
                # Docker 29 can omit Volumes. A map lookup yields JSON null
                # for that absent key without relaxing the other required fields.
                info = self._command(home, "image", "inspect", "--format",
                                     '{{.Os}} {{json (index .Config "Volumes")}} {{.Id}}', self._image)
                if info != f"linux null {self._image}":
                    return False
                answer = self._execute(home, {"operation": "check", "cpus": 1, "memory_mib": 1024}, timeout=30)
                if self.instance and self._containers(home):
                    return False
            if (answer.get("isolation") is not True or answer.get("offline") is not True
                    or not isinstance(answer["adapters"], list) or not isinstance(answer["simulators"], list)
                    or not set(answer["adapters"]) <= set(ADAPTERS.values())
                    or not set(answer["simulators"]) <= {"mock-sim", "mujoco", "libero"}
                    or "numpy-mlp" not in answer["adapters"] or "mock-sim" not in answer["simulators"]):
                return False
            self.adapters, self.simulators = answer["adapters"], answer["simulators"]
            self._ready = True
            return True
        except (IsolationError, OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError, AttributeError):
            return False

    def _command(self, home, *args, payload=None, timeout=10):
        return subprocess.run(
            [self._docker, "--host=unix:///var/run/docker.sock", *args], env={"HOME": home, "PATH": os.defpath},
            cwd=home, input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout,
            check=True).stdout.decode().strip()

    def _containers(self, home):
        return self._command(home, "ps", "--all", "--quiet", "--no-trunc", "--filter",
                             f"label={WORKER_LABEL}={self.instance}").splitlines()

    def _recover(self, home):
        """Check every candidate before removing any. Never start a leftover."""
        leftovers = self._containers(home)
        details = '{{.Id}} {{.Image}} {{index .Config.Labels "' + WORKER_LABEL + '"}} {{.Name}}'
        for cid in leftovers:
            if not re.fullmatch("[a-f0-9]{64}", cid):
                raise IsolationError("Invalid container identity.", cleaned=False)
            found = self._command(home, "container", "inspect", "--format", details, cid)
            expected = f"{cid} {self._image} {self.instance} /robot-worker-{self.instance}-"
            if not re.fullmatch(re.escape(expected) + "[a-f0-9]{32}", found):
                raise IsolationError("Unconfirmed container ownership.", cleaned=False)
        for cid in leftovers:
            self._command(home, "rm", "--force", "--volumes", cid)
        if leftovers and self._containers(home):
            raise IsolationError("Worker cleanup unconfirmed.", cleaned=False)

    def _execute(self, home, header, *, timeout, inputs=(), progress=None, cancel=None):
        cpu, memory, gpu = header["cpus"], header["memory_mib"], header.get("gpu")
        if (type(timeout) not in (int, float) or not 0 < timeout <= 3600
                or type(cpu) is not int or not 1 <= cpu <= 4096
                or type(memory) is not int or not 128 <= memory <= 2**24
                or gpu is not None and (type(gpu) is not int or not 0 <= gpu <= 1023)):
            raise IsolationError("Invalid execution limit.")
        devices = (["--runtime=runc"] if gpu is None else
                   [f"--gpus=device={gpu}", "--env=NVIDIA_DRIVER_CAPABILITIES=compute,graphics"])
        labels = ([f"--label={WORKER_LABEL}={self.instance}",
                   f"--name=robot-worker-{self.instance}-{secrets.token_hex(16)}"] if self.instance else [])
        deadline = time.monotonic() + timeout
        _running(deadline, cancel)
        cid = self._command(
            home, "create", *labels, "--interactive", "--pull=never", "--network=none", "--read-only",
            "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges", "--log-driver=none",
            "--hostname=isolated", "--cgroupns=private", "--ipc=private", "--pids-limit=128",
            "--ulimit=nofile=256:256", "--ulimit=core=0:0", "--no-healthcheck", *devices,
            f"--cpus={cpu}", f"--memory={memory}m", f"--memory-swap={memory}m",
            f"--tmpfs=/job:rw,noexec,nosuid,nodev,mode=0700,uid=65534,gid=65534,size={memory}m",
            "--tmpfs=/tmp:rw,noexec,nosuid,nodev,size=64m", "--workdir=/opt/testbed",
            "--entrypoint=/usr/bin/env", self._image, "-i", "HOME=/job", "PATH=/usr/local/bin:/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE=1", "ROBOT_TESTBED_ENV_FILE=/dev/null", "OPENBLAS_NUM_THREADS=1",
            "HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1", "timeout", "-s", "KILL", str(timeout),
            "python3", "-B", "-m", "testbed.pool_job")
        if not re.fullmatch("[a-f0-9]{64}", cid):
            self._quarantined = True
            raise IsolationError("Invalid isolation runtime.", cleaned=False)
        try:
            _running(deadline, cancel)
            with subprocess.Popen([self._docker, "--host=unix:///var/run/docker.sock", "start",
                                   "--attach", "--interactive", cid], env={"HOME": home, "PATH": os.defpath},
                                  cwd=home, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL) as process:
                try:
                    return _exchange(process, header, inputs, progress, deadline, cancel)
                except subprocess.CalledProcessError as error:
                    if error.returncode == 125:
                        self._ready = False
                        self.adapters, self.simulators = [], []
                        raise IsolationError("Worker isolation unavailable.") from None
                    raise IsolationError("Isolated execution failed.") from None
                finally:
                    if process.poll() is None:
                        process.kill()
        finally:
            try:
                self._command(home, "rm", "--force", "--volumes", cid)
            except (OSError, subprocess.SubprocessError):
                self._quarantined = True
                raise IsolationError("Worker cleanup unconfirmed.", cleaned=False) from None

    def run(self, request, files, *, plugins=(), cpus=1, memory_mib=1024, gpu=None, progress=None,
            timeout=3600, cancel=None):
        if not self._ready or self._quarantined:
            raise IsolationError("Worker isolation unavailable.")
        try:
            request = execution_request(request)
            packages = selected_packages(request, plugins)
            if (request["model"]["adapter"] not in self.adapters
                    or request["environment"] not in self.simulators and
                    not any(p["kind"] == "simulator" for p in packages)):
                raise IsolationError("Required capability unavailable.")
            items, inputs = [], []
            for name, (source, digest) in files.items():
                if isinstance(source, bytes):
                    size = len(source)
                elif isinstance(source, Path) and source.absolute() == source.resolve() and source.is_file():
                    size = source.stat().st_size
                else:
                    raise ValueError
                items.append([name, size, digest])
                inputs.append(source)
            validate_files(request, items)
            if sum(item[1] for item in items) >= memory_mib * 1024**2:
                raise IsolationError("Model exceeds the memory limit.")
            header = {"operation": "run", "request": request, "files": items,
                      "plugins": packages,
                      "cpus": cpus, "memory_mib": memory_mib, "gpu": gpu}
            with tempfile.TemporaryDirectory() as home:
                answer = self._execute(home, header, timeout=timeout, inputs=inputs, progress=progress, cancel=cancel)
            return read_evidence(request, answer)
        except IsolationError:
            raise
        except Exception:
            raise IsolationError("Isolated execution failed.") from None

    def trial(self, reviewed, *, cancel=None, timeout=5):
        if not self._ready or self._quarantined:
            raise IsolationError("Worker isolation unavailable.")
        try:
            package = checked_package(reviewed)
            header = {"operation": "trial", "plugins": [package], "cpus": 1, "memory_mib": 1024}
            with tempfile.TemporaryDirectory() as home:
                result = self._execute(home, header, timeout=min(timeout, 5), cancel=cancel)
            if result != {"passed": package["digest"]}:
                raise IsolationError("Isolated plugin trial failed.")
            return True
        except IsolationError:
            raise
        except Exception:
            raise IsolationError("Isolated plugin trial failed.") from None

"""Install a pool worker on a dedicated Linux host with systemd encrypted credentials."""
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .pool_isolation import worker_instance
from .worker_client import WorkerError

ROOT = Path("/")
UNIT = "robot-testbed-worker.service"
SYSTEMCTL = "/usr/bin/systemctl"
CREDS = "/usr/bin/systemd-creds"


class ServiceError(ValueError):
    """Safe operator guidance without subprocess output or credential data."""


def _run(*command, data=b""):
    try:
        return subprocess.run(list(command), input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              check=True, timeout=60, env={"PATH": os.defpath}).stdout
    except (OSError, subprocess.SubprocessError):
        if command[0] == CREDS:
            raise ServiceError("Check systemd-creds support and the local host key.") from None
        raise ServiceError("Check systemctl and retry the same install command.") from None


def _trusted(path, *, directory=False, private=False):
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if (not valid or info.st_uid != os.geteuid() or info.st_mode & 0o022
            or private and info.st_mode & 0o077):
        raise ServiceError("Untrusted worker path.")


def _parents(path):
    current = ROOT
    _trusted(current, directory=True)
    for part in path.parent.relative_to(ROOT).parts:
        if part == "..":
            raise ServiceError("Use a canonical path.")
        current /= part
        _trusted(current, directory=True)


def _executable(path, links=8):
    if not re.fullmatch(r"/[A-Za-z0-9_+./-]+", str(path)):
        raise ServiceError("Unsupported executable path.")
    _parents(path)
    if links and path.is_symlink():
        # A virtual environment commonly links its interpreter to /usr/bin.
        _executable(path.parent / os.readlink(path), links - 1)
    else:
        _trusted(path)


def _present(path):
    try:
        _trusted(path, private=True)
    except FileNotFoundError:
        return False
    return True


def _unit(script, credential):
    return f"""[Unit]
Description=Robot ML Testbed pool worker
Wants=network-online.target
After=network-online.target docker.service

[Service]
Type=exec
LoadCredentialEncrypted=identity:{credential}
ExecStart={sys.executable} -I -B {script} --service
Restart=on-failure
RestartSec=15s
RestartPreventExitStatus=77
UMask=0077
LimitCORE=0
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths={ROOT / "var/lib/robot-testbed-worker"}

[Install]
WantedBy=multi-user.target
""".encode()


def _seal(data):
    sealed = _run(CREDS, "encrypt", "--with-key=host", "--name=identity", "-", "-", data=data)
    if not sealed or data in sealed or _unseal(sealed) != data:
        raise ServiceError("Encryption failed.")
    return sealed


def _unseal(sealed):
    return _run(CREDS, "decrypt", "--name=identity", "-", "-", data=sealed)


def _create(path, content):
    # Publish complete, private files without replacing anything already on disk.
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".worker-") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
        os.link(stream.name, path)
    directory = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def validate_settings(origin, image, gpu_mib):
    if (not isinstance(origin, str) or not origin.startswith("https://") or not isinstance(image, str)
            or not re.fullmatch("sha256:[0-9a-f]{64}", image) or not isinstance(gpu_mib, list)
            or len(gpu_mib) > 128 or any(type(n) is not int or not 0 < n < 2**31 for n in gpu_mib)):
        raise ServiceError("Use the lab HTTPS origin, approved local image ID and usable MiB per GPU.")


def _identity(data, instance):
    saved = json.loads(data)
    if (not isinstance(saved, dict) or saved.pop("instance", None) != instance
            or set(saved) != {"origin", "image", "gpu_mib", "token"} or not isinstance(saved["token"], str)
            or not re.fullmatch("[A-Za-z0-9_-]{43}", saved["token"])):
        raise ServiceError("Invalid worker identity.")
    validate_settings(saved["origin"], saved["image"], saved["gpu_mib"])
    return saved


def _enroll(client, prompt, credential, settings, state):
    pending = credential.parent / "enrolling"
    uncertain = "Incomplete enrollment. Check Machine pool and retire any orphaned identity before retrying."
    if _present(pending):
        raise ServiceError(uncertain)
    _seal(b"worker credential preflight")
    state.mkdir(mode=0o700, exist_ok=True)
    _trusted(state, directory=True, private=True)
    if any(path.name != "instance-id" for path in state.iterdir()):
        raise ServiceError("Conflicting service state.")
    with worker_instance(state, initialize=True) as instance:
        def save(token):
            data = json.dumps(dict(settings, instance=instance, token=token)).encode()
            _create(credential, _seal(data))

        # A lost response may mean the single-use code has already been consumed.
        code = prompt()
        _create(pending, b"pending")
        try:
            client.enroll(code, save=save)
        except (WorkerError, ServiceError, OSError) as error:
            if isinstance(error, WorkerError) and error.status == 401:
                pending.unlink()
                raise ServiceError("Invalid or expired code. Issue a fresh code in Machine pool.") from None
            raise ServiceError(uncertain) from None
        pending.unlink()


def install(client, args, script, prompt):
    if os.getuid() != 0:
        raise ServiceError("Install as root.")
    config = ROOT / "etc/robot-testbed-worker"
    state = ROOT / "var/lib/robot-testbed-worker"
    unit = ROOT / "etc/systemd/system" / UNIT
    credential = config / "identity.cred"
    _executable(Path(sys.executable))
    _executable(script, links=0)
    for target in (config, state, unit):
        _parents(target)
    config.mkdir(mode=0o700, exist_ok=True)
    _trusted(config, directory=True, private=True)
    lock = os.open(config, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        settings = dict(origin=args.origin, image=args.image, gpu_mib=args.gpu_mib)
        contents = _unit(script, credential)
        installed, enrolled = _present(unit), _present(credential)
        if installed:
            if not enrolled or unit.read_bytes() != contents:
                raise ServiceError("Conflicting service.")
        elif _run(SYSTEMCTL, "list-unit-files", "--no-legend", "--no-pager", UNIT).strip():
            raise ServiceError("Existing service.")
        for base in ("etc", "run", "usr/lib", "usr/local/lib"):
            if os.path.lexists(ROOT / base / "systemd/system" / (UNIT + ".d")):
                raise ServiceError("Conflicting service overrides.")
        if enrolled:
            _trusted(state, directory=True, private=True)
            _trusted(state / "instance-id", private=True)
            data = _unseal(credential.read_bytes())
            saved = _identity(data, (state / "instance-id").read_text())
            del saved["token"]
            if saved != settings:
                raise ServiceError("Conflicting worker identity.")
        else:
            _enroll(client, prompt, credential, settings, state)
        if not installed:
            _create(unit, contents)
        _run(SYSTEMCTL, "daemon-reload")
        _run(SYSTEMCTL, "enable", "--now", UNIT)
    finally:
        os.close(lock)


@contextmanager
def installed():
    state = ROOT / "var/lib/robot-testbed-worker"
    directory = ROOT / "run/credentials" / UNIT
    if sys.platform != "linux" or os.getuid() != 0 or os.getenv("CREDENTIALS_DIRECTORY") != str(directory):
        raise ServiceError("Requires the installed worker service.")
    _parents(state)
    with worker_instance(state) as instance:
        _parents(directory)
        _trusted(directory, directory=True, private=True)
        credential = directory / "identity"
        _trusted(credential, private=True)
        yield _identity(credential.read_bytes(), instance), instance, state / "cache"

"""The SSH runtime: a request's runs execute on a remote Linux machine, with or without Docker there.

A request names it with settings:

    "runtime": {"name": "ssh", "host": "lab-gpu", "port": 22, "python": "python3",
                "docker": false, "identity_secret": "LAB_SSH_KEY",
                "connect_timeout": 10, "timeout": 3600}

Only `host` is required; it may be an alias from ~/.ssh/config. The testbed's code (its
package, docker/ and the model-type plugins) and each model file are copied to
~/.cache/robot-testbed on the remote machine, named by content hash, so they are sent
only once. The batch then runs there with `python -m testbed.worker`, or in a container
when `docker` is true (the image comes from the model type's Docker settings, built or
pulled on the remote machine). Results and step logs come back on stdout.

Credentials: ssh's own setup (agent, ~/.ssh/config) by default; or `identity_secret`
names a secret holding a private key, base64-encoded on one line
(`base64 < key | tr -d '\\n' | python scripts/manage_secrets.py set LAB_SSH_KEY`). That key is
written to a private temporary file for the ssh command only and removed afterwards; it
is never given to the model. Secret values for the model travel on stdin, never on a
command line. ssh runs in batch mode, so it never waits for a password or host-key prompt:
a machine it cannot reach is an error with ssh's reason. `timeout` limits each step
separately (the check of what is already there, the upload, the run), so a first request
that must upload large models can take up to about three times it.
"""
import base64
import binascii
import copy
import hashlib
import io
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from . import secrets as secret_store
from .runner import dut_label
from .plugin_folders import added_sha256
from .remote_runs import CODE_CHECK, POLL_INTERVAL, MachineJob, code_digest, sbatch_options
from .runtimes import (
    DEFAULT_DOCKERFILE, DEFAULT_TIMEOUT, REPO, DockerRuntime, Runtime, RuntimeFailure, check_named_models, parse_probe,
    parse_results,
)

REMOTE_ROOT = '"$HOME/.cache/robot-testbed"'
HOST = re.compile(r"^[A-Za-z0-9_.@:%\[\]-]+$")
SKIP = {"__pycache__", ".DS_Store", ".pytest_cache"}
SETTINGS = ("host", "port", "python", "docker", "identity_secret", "connect_timeout", "timeout")
# On a registered remote machine (testbed/remote_runs.py) its entry gives host, Python and key, and the
# scheduler is the machine's: the request names only the machine.
MACHINE_SETTINGS = ("machine", "poll_interval", "timeout")


def _positive(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def _files(folder):
    """Every file under `folder` that belongs in the bundle, sorted, as (path, relative path)."""
    out = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if path.is_file() and not SKIP & set(relative.parts) and path.suffix != ".pyc":
            out.append((path, relative))
    return out


def _hash_files(files):
    digest = hashlib.sha256()
    for path, relative in files:
        digest.update(str(relative).encode() + b"\0")
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        digest.update(b"\0")
    return digest.hexdigest()


def ssh_command(host, connect_timeout, port=None, key_file=None, config_file=None):
    """ssh in batch mode (it never prompts for a password, code or host key) to `host`; the remote command follows.

    `config_file` is an ssh config file to read instead of ~/.ssh/config (ssh's -F)."""
    args = ["ssh"] + (["-F", str(config_file)] if config_file is not None else []) + [
        "-T", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={math.ceil(connect_timeout)}",
        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
    ]
    if port is not None:
        args += ["-p", str(port)]
    if key_file is not None:
        args += ["-i", str(key_file), "-o", "IdentitiesOnly=yes"]
    return args + ["--", host]


def write_key_file(value, folder, secret_name):
    """Write the private key held (base64) in a secret to a mode-0600 file in `folder`, for ssh only."""
    try:
        key = base64.b64decode("".join(value.split()), validate=True)
    except (binascii.Error, ValueError):
        key = b""
    if b"PRIVATE KEY" not in key:
        raise RuntimeFailure(f"the secret {secret_name} must hold a private key, base64-encoded on one line")
    path = Path(folder) / "identity"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key)
    return path


class SSHRuntime(Runtime):
    name = "ssh"

    @classmethod
    def check_settings(cls, settings):
        if "machine" in settings:
            unknown = set(settings) - set(MACHINE_SETTINGS)
            if unknown:
                raise ValueError(f"the ssh runtime on a registered remote machine takes {', '.join(MACHINE_SETTINGS)}; "
                                 f"the machine's entry gives the rest, not {', '.join(sorted(unknown))}")
            if not isinstance(settings["machine"], str) or not settings["machine"]:
                raise ValueError("the ssh runtime's 'machine' must name a registered remote machine")
            for key in ("poll_interval", "timeout"):
                if key in settings and not _positive(settings[key]):
                    raise ValueError(f"the ssh runtime's '{key}' must be a positive number of seconds")
            return
        unknown = set(settings) - set(SETTINGS)
        if unknown:
            raise ValueError(f"the ssh runtime has no setting {', '.join(sorted(unknown))} (settings: {', '.join(SETTINGS)})")
        host = settings.get("host")
        if not isinstance(host, str) or not HOST.match(host) or host.startswith("-"):
            raise ValueError("the ssh runtime needs a 'host': a host name, address or ~/.ssh/config alias, optionally user@host")
        port = settings.get("port", 22)
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ValueError("the ssh runtime's 'port' must be a whole number from 1 to 65535")
        if not isinstance(settings.get("python", "python3"), str) or not settings.get("python", "python3"):
            raise ValueError("the ssh runtime's 'python' must name the remote Python command")
        if not isinstance(settings.get("docker", False), bool):
            raise ValueError("the ssh runtime's 'docker' must be true or false")
        if "identity_secret" in settings:
            secret_store.check_name(settings["identity_secret"])
        for key in ("connect_timeout", "timeout"):
            if key in settings and not _positive(settings[key]):
                raise ValueError(f"the ssh runtime's '{key}' must be a positive number of seconds")

    @classmethod
    def secret_names(cls, settings):
        return [settings["identity_secret"]] if "identity_secret" in settings else []

    def __init__(self, model_type, settings=None):
        super().__init__(model_type)
        self.plugin_folders = []
        self.class_probe = hasattr(model_type, "environments") and model_type.sha256 is not None
        if self.class_probe:
            self.include_plugin("simulators", model_type.environments, model_type.name)
        settings = settings or {}
        self.machine_name = settings.get("machine")  # a registered remote machine: the run goes through a job there
        self.machine = None  # its RemoteMachine, from use_machines
        self.job = None
        if self.machine_name is not None:
            self.poll_interval = settings.get("poll_interval", POLL_INTERVAL)
            self.timeout = settings.get("timeout", DEFAULT_TIMEOUT)  # for the upload
            self.scheduler = None  # the machine's, found by prepare
            return
        self.host = settings["host"]
        self.port = settings.get("port")  # None: ssh's own choice, e.g. an ~/.ssh/config alias's Port
        self.python = settings.get("python", "python3")
        self.docker = DockerRuntime(model_type) if settings.get("docker") else None
        self.identity_secret = settings.get("identity_secret")
        self.connect_timeout = settings.get("connect_timeout", 10)
        self.timeout = settings.get("timeout", self.docker.timeout if self.docker else DEFAULT_TIMEOUT)

    @property
    def remote_job(self):
        """Whether the run goes through a job on a registered remote machine (polled, with stages and cancel)."""
        return self.machine_name is not None

    def use_machines(self, machines):
        """Take the registered remote machine the settings name from `machines` ({name: RemoteMachine})."""
        if self.machine_name is None:
            return
        self.machine = machines.get(self.machine_name)
        if self.machine is None:
            raise ValueError(f"no registered remote machine '{self.machine_name}' "
                             f"(registered: {', '.join(sorted(machines)) or 'none'})")

    def describe(self):
        if self.machine is not None:
            details = {"name": self.name, "machine": self.machine.name, "host": self.machine.host,
                       "python": self.machine.python, "scheduler": self.scheduler}
            if self.job is not None:
                details.update(run_folder=self.job.run_folder, job=self.job.job)
            return details
        details = {"name": self.name, "host": self.host}
        if self.port is not None:
            details["port"] = self.port
        if self.docker:
            details["image"] = self.docker.image or self.docker._built_tag()
        else:
            details["python"] = self.python
        return details

    def _detect_scheduler(self):
        """The machine's scheduler: its entry's override, else what is there (None if it cannot be reached)."""
        return self.machine.scheduler_now()

    def prepare(self, configs=()):
        if self.machine_name is not None:
            if self.machine is None:
                raise ValueError("the ssh runtime on a remote machine needs the registered machines (use_machines)")
            self.scheduler = self._detect_scheduler()
            model = configs[0]["dut"] if configs else {}
            if self.scheduler == "slurm":
                if "job_wall_time" not in (model.get("time_limits") or {}):
                    raise ValueError(f"remote machine '{self.machine.name}' has a scheduler (Slurm), so the model "
                                     "needs 'time_limits.job_wall_time' (seconds): the time the job asks Slurm for; "
                                     "there is no default")
                sbatch_options(model["launch_recipe"], model["time_limits"]["job_wall_time"], "/", "check")
            return
        check_named_models(configs, self.name)
        if shutil.which("ssh") is None:
            raise ValueError("the ssh runtime needs the 'ssh' command, which is not installed")

    # --- what is sent -------------------------------------------------------------

    def include_plugin(self, root, plugins, name):
        """Keep the loader's snapshot until upload, even if preparing the job takes time."""
        self.plugin_folders.append((root, plugins, name))

    def _code_files(self):
        """The testbed package, docker/, the request's model type and selected plugin folders.

        Keep each selected folder's own name and every file its hash covers, including any bytecode.
        """
        files = [(p, Path("testbed") / r) for p, r in _files(REPO / "testbed")]
        files += [(p, Path("docker") / r) for p, r in _files(DEFAULT_DOCKERFILE.parent)]
        if not self.class_probe:
            own = self.model_type.folder.resolve()
            files += [(p, Path("model_types") / own.name / r) for p, r in _files(own)]
        for root, plugins, name in self.plugin_folders:
            added_sha256(plugins, name)  # refuse a changed folder before sending any of its contents
            folder, snapshot = plugins.added[name]
            for path in sorted(snapshot):
                if (folder / path).is_symlink():  # remote_runs.CODE_CHECK accepts ordinary files only
                    raise ValueError(f"{folder / path}: a symbolic link cannot be sent as plugin code over SSH. "
                                     "Replace it with a regular file and restart the testbed")
                files.append((folder / path, Path(root) / folder.name / path))
        return files

    def _dockerfile_in_bundle(self):
        dockerfile = self.docker.dockerfile.resolve()
        if dockerfile.parent == DEFAULT_DOCKERFILE.parent.resolve():
            return Path("docker") / dockerfile.name
        root = "simulators" if self.class_probe else "model_types"
        return Path(root) / self.model_type.folder.name / dockerfile.relative_to(self.model_type.folder.resolve())

    @staticmethod
    def _model_files(configs):
        """Configurations with each model path pointed at its remote copy, and {remote path: local path}."""
        remote_configs = [copy.deepcopy(config) for config in configs]  # separately: configs share model specs
        models, remote_of = {}, {}
        for config in remote_configs:
            for spec in (config.get("dut"), (config.get("reference") or {}).get("dut")):
                if not (isinstance(spec, dict) and isinstance(spec.get("path"), str)):
                    continue
                local = Path(spec["path"]).resolve()
                if local not in remote_of:  # each file is hashed once
                    content = _hash_files(_files(local) if local.is_dir() else [(local, Path(""))])
                    suffix = re.sub(r"[^A-Za-z0-9.]", "", local.suffix)[:16]
                    remote_of[local] = f"models/{content}{suffix}"
                    models[remote_of[local]] = local
                spec["path"] = remote_of[local]
        return remote_configs, models

    # --- talking to the remote machine -----------------------------------------------

    def _ssh(self, key_file):
        return ssh_command(self.host, self.connect_timeout, self.port, key_file)

    def _call(self, ssh, script, what, stdin=None, input=None):
        command = ssh + ["sh -c " + shlex.quote(script)]  # sh, whatever the remote login shell is
        try:
            done = subprocess.run(command, stdin=stdin, input=input, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as error:
            raise RuntimeFailure(f"the {what} on {self.host} over SSH did not finish within {self.timeout} s") from error
        err = done.stderr.decode(errors="replace").strip()[-2000:]
        if done.returncode == 255:
            raise RuntimeFailure(f"cannot reach {self.host} over SSH: {err or 'ssh exited with 255'}")
        if done.returncode != 0:
            raise RuntimeFailure(f"the {what} on {self.host} failed: {err or f'exit status {done.returncode}'}")
        return done.stdout.decode(errors="replace")

    def _key_file(self, value, folder):
        return write_key_file(value, folder, self.identity_secret)

    def _upload(self, ssh, code_id, code_files, models, missing, folder):
        bundle = Path(folder) / "upload.tar.gz"
        with tarfile.open(bundle, "w:gz") as tar:
            if f"code/{code_id}" in missing:
                for path, relative in code_files:
                    tar.add(path, arcname=f"code/{code_id}/{relative}", recursive=False)
            for remote_path, local in models.items():
                if remote_path in missing:
                    tar.add(local, arcname=remote_path)
        script = (
            f"set -e; root={REMOTE_ROOT}; mkdir -p \"$root/code\" \"$root/models\"; "
            "stage=$(mktemp -d \"$root/.upload.XXXXXX\"); trap 'rm -rf \"$stage\"' EXIT; "
            "tar -xzf - -C \"$stage\"; "
            # Named by content hash, so a copy another upload already moved in is the same: keep it.
            f"if [ -d \"$stage/code/{code_id}\" ] && [ ! -e \"$root/code/{code_id}\" ]; then "
            f"mv \"$stage/code/{code_id}\" \"$root/code/{code_id}\"; fi; "
            "for f in \"$stage\"/models/*; do if [ -e \"$f\" ] && [ ! -e \"$root/models/${f##*/}\" ]; then "
            "mv \"$f\" \"$root/models/\"; fi; done"
        )
        with open(bundle, "rb") as handle:
            self._call(ssh, script, "upload", stdin=handle)

    def run_script(self, code_id, digest=None):
        """The remote command that runs one batch (configurations and secrets arrive on stdin)."""
        code = f"\"$root/code/{code_id}\""
        worker = "-m testbed.worker"
        if digest:  # check cached plugin code before Python can import it, also inside Docker
            location = code if self.docker is None else "/testbed"
            worker = f"-I -c {shlex.quote(CODE_CHECK)} {location} {digest} worker"
        if self.docker is None:
            return (
                f"root={REMOTE_ROOT}; cd \"$root\" && PYTHONPATH={code} PYTHONDONTWRITEBYTECODE=1 "
                f"exec {shlex.quote(self.python)} {worker}"
            )
        if self.docker.image is not None:
            image = shlex.quote(self.docker.image)
            get_image = f"docker image inspect {image} >/dev/null 2>&1 || docker pull {image} >&2"
        else:
            image = shlex.quote(self.docker._built_tag())
            dockerfile = self._dockerfile_in_bundle()
            get_image = (
                f"docker image inspect {image} >/dev/null 2>&1 || docker build -t {image} "
                f"-f {code}/{shlex.quote(str(dockerfile))} {code}/{shlex.quote(str(dockerfile.parent))} >&2"
            )
        network = ("" if self.docker.network else "--network none ") + ("--gpus all " if self.docker.gpus else "")
        return (
            f"root={REMOTE_ROOT}; cd \"$root\" && {{ {get_image}; }} && exec docker run --rm -i {network}"
            f"--mount \"type=bind,source=$root/code/{code_id},target=/testbed,readonly\" "
            "--mount \"type=bind,source=$root/models,target=/work/models,readonly\" "
            f"-w /work -e PYTHONPATH=/testbed {image} python {worker}"
        )

    def _code_id(self, code_files):
        return _hash_files(code_files)[:16]

    def run(self, configs, secrets=None, run_folder=None, progress=None, cancel=None, environment_needs=None):
        if self.machine_name is not None:
            if self.scheduler is None:
                raise RuntimeFailure(f"cannot reach {self.machine.name} ({self.machine.host}) over SSH to find its "
                                     "scheduler")
            self.job = MachineJob(self, self.machine, self.scheduler, self.poll_interval, self.timeout)
            return self.job.run(configs, dict(secrets or {}), run_folder, progress, cancel, environment_needs)
        out = self._exchange(configs, secrets)
        results = parse_results(out, len(configs), "the remote run")
        for (outcome, _), config in zip(results, configs):
            if not isinstance(outcome, Exception):
                outcome.dut = dut_label(config["dut"])  # the local name, not the remote copy's
        return results

    def probe(self, spec, secrets=None):
        self.prepare([])
        return parse_probe(self._exchange([], secrets, {"probe": spec}), "the remote run")

    def _exchange(self, configs, secrets, payload=None):
        """Send code and models if needed, run the worker remotely with its input on stdin, return its output."""
        secrets = dict(secrets or {})
        identity = secrets.pop(self.identity_secret, None) if self.identity_secret else None  # for ssh only
        code_files = self._code_files()
        code_id = _hash_files(code_files)[:16]
        digest = code_digest(code_files) if getattr(self, "plugin_folders", ()) else None
        remote_configs, models = self._model_files(configs)
        with tempfile.TemporaryDirectory(prefix="robot-testbed-ssh-") as folder:  # private: mode 0700
            key_file = self._key_file(identity, folder) if identity is not None else None
            ssh = self._ssh(key_file)
            wanted = [f"code/{code_id}"] + sorted(models)
            check = f"root={REMOTE_ROOT}; for p in {' '.join(shlex.quote(p) for p in wanted)}; do [ -e \"$root/$p\" ] || echo \"$p\"; done"
            missing = set(self._call(ssh, check, "connection check").split())
            if missing:
                self._upload(ssh, code_id, code_files, models, missing, folder)
            payload = {"configs": remote_configs} if payload is None else dict(payload)
            batch = json.dumps(dict(payload, env=secrets)).encode()
            return self._call(ssh, self.run_script(code_id, digest), "remote run", input=batch)

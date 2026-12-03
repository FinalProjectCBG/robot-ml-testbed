"""Runtimes: where a request's scenario runs execute.

Every runtime has the same interface: `run(configs)` takes the scenario configurations
of one request (baseline first) and returns, per configuration, (ResultRecord, step log)
or (exception, step log). The whole run (model, environment adapter and runner)
happens on the runtime. Add a runtime with `register_runtime`; the picker, runner
and report do not change.
"""
import hashlib
import json
import subprocess
from pathlib import Path

from .models import MODELS
from .monitor import Violation
from .runner import ResultRecord, run_scenario

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DOCKERFILE = REPO / "docker" / "Dockerfile"
CONTAINER_REPO = "/testbed"
CORE_MODELS = frozenset(MODELS)  # named models every container knows without plugin code
DEFAULT_TIMEOUT = 3600  # seconds for one request's batch


class ScenarioError(Exception):
    """A scenario that raised on another runtime; its message is the original error's repr."""


class RuntimeFailure(RuntimeError):
    """The runtime itself failed (not one scenario): nothing it returned can be trusted."""


class Runtime:
    name = None

    def __init__(self, model_type):
        self.model_type = model_type

    def describe(self):
        """What the report records about this runtime."""
        return {"name": self.name}

    def prepare(self, configs=()):
        """Check the runtime can run these configurations, before any runs. Raise ValueError if it cannot."""

    def run(self, configs):
        raise NotImplementedError


class LocalRuntime(Runtime):
    """Runs in this Python process."""

    name = "local"

    def run(self, configs):
        results = []
        for config in configs:
            trace = []
            try:
                results.append((run_scenario(config, trace=trace), trace))
            except Exception as error:  # one broken scenario must not lose the others' results
                results.append((error, trace))
        return results


def _record(data):
    data = dict(data)
    data["violations"] = [Violation(**v) for v in data["violations"]]
    return ResultRecord(**data)


def _model_paths(config):
    for spec in (config.get("dut"), (config.get("reference") or {}).get("dut")):
        if isinstance(spec, dict) and isinstance(spec.get("path"), str):
            yield Path(spec["path"]).resolve()


class DockerRuntime(Runtime):
    """Runs the whole batch in one container.

    The image is the model type's `runtime.docker.image`, or one built from its
    `runtime.docker.dockerfile` (a path inside the plugin folder), or the testbed's
    default image (docker/Dockerfile). The repository is mounted read-only at /testbed,
    and each model file read-only at its own path, so configurations need no rewriting.
    """

    name = "docker"

    def __init__(self, model_type):
        super().__init__(model_type)
        docker = ((model_type.manifest.get("runtime") or {}).get("docker") or {}) if model_type else {}
        self.image = docker.get("image")
        self.network = bool(docker.get("network", False))
        self.timeout = docker.get("timeout", DEFAULT_TIMEOUT)
        self.dockerfile = model_type.folder / docker["dockerfile"] if docker.get("dockerfile") else None
        if self.image is None and self.dockerfile is None:
            self.dockerfile = DEFAULT_DOCKERFILE

    def describe(self):
        return {"name": self.name, "image": self.image or self._built_tag()}

    def _built_tag(self):
        digest = hashlib.sha256(self.dockerfile.read_bytes()).hexdigest()[:12]
        return f"robot-testbed-{self.model_type.name if self.dockerfile != DEFAULT_DOCKERFILE else 'base'}:{digest}"

    def _docker(self, *args, **kwargs):
        try:
            return subprocess.run(["docker", *args], capture_output=True, text=True, **kwargs)
        except FileNotFoundError as error:
            raise ValueError("the docker runtime needs the 'docker' command, which is not installed") from error

    def prepare(self, configs=()):
        from .request import plugin_model_names

        known = CORE_MODELS | plugin_model_names()
        for config in configs:
            for field_name, spec in (("model", config.get("dut")), ("reference", (config.get("reference") or {}).get("dut"))):
                if isinstance(spec, str) and spec not in known:
                    raise ValueError(
                        f"{field_name} '{spec}' was registered in this Python process, so a container cannot load it: "
                        "use the local runtime, or ship the model in a model-type plugin's code"
                    )
        info = self._docker("info", "--format", "{{.ServerVersion}}")
        if info.returncode != 0:
            raise ValueError(f"the docker runtime is not available: {info.stderr.strip() or 'docker info failed'}")
        if self.image is not None:
            if self._docker("image", "inspect", self.image).returncode != 0:
                pulled = self._docker("pull", self.image)
                if pulled.returncode != 0:
                    raise ValueError(f"cannot get docker image '{self.image}': {pulled.stderr.strip()}")
            return
        tag = self._built_tag()
        if self._docker("image", "inspect", tag).returncode != 0:
            built = self._docker("build", "-t", tag, "-f", str(self.dockerfile), str(self.dockerfile.parent))
            if built.returncode != 0:
                raise ValueError(f"cannot build docker image from '{self.dockerfile}': {built.stderr.strip()[-2000:]}")

    def command(self, configs):
        image = self.image or self._built_tag()
        mounts = [f"type=bind,source={REPO},target={CONTAINER_REPO},readonly"]
        for path in sorted({p for config in configs for p in _model_paths(config)}):
            if "," in str(path):
                raise ValueError(f"the docker runtime cannot mount a model path with a comma: '{path}'")
            mounts.append(f"type=bind,source={path},target={path},readonly")
        args = ["run", "--rm", "-i"] + ([] if self.network else ["--network", "none"])
        for mount in mounts:
            args += ["--mount", mount]
        return args + ["-w", CONTAINER_REPO, image, "python", "-m", "testbed.worker"]

    def run(self, configs):
        try:
            done = self._docker(*self.command(configs), input=json.dumps(configs), timeout=self.timeout)
        except subprocess.TimeoutExpired as error:
            raise RuntimeFailure(f"the docker run did not finish within {self.timeout} s") from error
        if done.returncode != 0:
            raise RuntimeFailure(f"the docker run failed: {done.stderr.strip()[-2000:]}")
        try:
            results = json.loads(done.stdout)["results"]
        except (ValueError, KeyError) as error:
            raise RuntimeFailure(f"the docker run returned no results: {done.stdout[-500:]!r}") from error
        if len(results) != len(configs):
            raise RuntimeFailure(f"the docker run returned {len(results)} results for {len(configs)} scenarios")
        out = []
        for item in results:
            if "error" in item:
                out.append((ScenarioError(item["error"]), item["trace"]))
            else:
                out.append((_record(item["record"]), item["trace"]))
        return out


RUNTIMES = {"local": LocalRuntime, "docker": DockerRuntime}
DEFAULT_RUNTIME = "docker"


def register_runtime(name, runtime_class):
    """Make a runtime available to requests under `name`."""
    if name in RUNTIMES and RUNTIMES[name] is not runtime_class:
        raise ValueError(f"runtime '{name}' is already registered")
    RUNTIMES[name] = runtime_class

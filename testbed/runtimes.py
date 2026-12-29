"""Runtimes: where a request's scenario runs execute.

Every runtime has the same interface. A request names it as text ("docker") or as an
object with settings ({"name": "ssh", "host": ...}); `check_settings` checks those before
anything runs and `secret_names` lists the secrets the runtime itself needs. `run(configs, secrets)` takes the scenario
configurations of one request (baseline first) and the secret values it needs
({name: value}, made available to the model as environment variables), and returns,
per configuration, (ResultRecord, step log) or (exception, step log). A runtime must not
write secret values anywhere; the caller blanks them in everything it returns. The whole run (model, environment adapter and runner)
happens on the runtime. Add a runtime with `register_runtime`; the picker, runner
and report do not change.
"""
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

from .environments import ENVIRONMENTS, is_program, load_environments
from .plugin_folders import added_sha256, why_broken
from .model_process import StartupFailure, uses_model_process
from .processes import RunProcesses
from .models import MODELS
from .monitor import Violation
from .runner import ResultRecord, probe_environment, run_scenario
from .secrets import Redactor, RedactingStream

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

    @classmethod
    def check_settings(cls, settings):
        """Check the request's settings for this runtime. Raise ValueError if they are wrong."""
        if settings:
            raise ValueError(f"the {cls.name} runtime takes no settings, but the request gives {', '.join(sorted(settings))}")

    @classmethod
    def secret_names(cls, settings):
        """Secrets the runtime itself needs (e.g. credentials); resolved with the request's own."""
        return []

    def __init__(self, model_type, settings=None):
        self.model_type = model_type

    def describe(self):
        """What the report records about this runtime."""
        return {"name": self.name}

    def prepare(self, configs=()):
        """Check the runtime can run these configurations, before any runs. Raise ValueError if it cannot."""

    def run(self, configs, secrets=None):
        raise NotImplementedError

    def probe(self, spec, secrets=None):
        """Check an environment adapter works on this runtime (see runner.probe_environment).

        Returns what the probe saw; raises ScenarioError (or ValueError, locally) with the reason if not."""
        raise NotImplementedError


class LocalRuntime(Runtime):
    """Runs in this Python process."""

    name = "local"
    environment = None  # what the run's environment process declared in its first hello, if there was one

    def run(self, configs, secrets=None, run_folder=None, trace_for=None, finished=None, cancel=None):
        """`run_folder`: where model and environment processes keep their standard error (default: a folder deleted after).

        `cancel` (a threading.Event), once set, stops the run: its model and environment processes are killed, the
        scenario they were in and every one after it end as errors saying the user cancelled the run.

        `trace_for(index, config)`, if given, returns the list each scenario's step log goes into (e.g. one that is also
        written to a file as it grows); `finished(index, config, record or exception)` hears each scenario's end."""
        trace_for = trace_for or (lambda index, config: [])
        finished = finished or (lambda index, config, outcome: None)
        secrets = secrets or {}
        redactor = Redactor(secrets)
        processes = RunProcesses(run_folder, redactor)
        finished_all = threading.Event()
        if cancel is not None:
            def stop_when_cancelled():
                while not finished_all.is_set():
                    if cancel.wait(0.1):
                        processes.stop_all()
                        return

            threading.Thread(target=stop_when_cancelled, daemon=True).start()
        saved_env = {name: os.environ.get(name) for name in secrets}
        saved_streams = sys.stdout, sys.stderr
        os.environ.update(secrets)
        if secrets:  # whatever the model prints is blanked on its way out
            sys.stdout, sys.stderr = RedactingStream(sys.stdout, redactor), RedactingStream(sys.stderr, redactor)
        try:
            results, stopped = [], None
            failed_reference = reference_failure = None
            for index, config in enumerate(configs):
                trace = trace_for(index, config)
                if cancel is not None and cancel.is_set():  # nothing more runs once the user cancelled
                    results.append((ScenarioError("the run was cancelled by the user before this scenario ran"), trace))
                    finished(index, config, results[-1][0])
                    continue
                # A matched reference can be either the observer or the driver of a control run.
                reference = (config.get("reference") or {}).get("dut")
                blocked = stopped
                if reference_failure and failed_reference in (config["dut"], reference):
                    blocked = reference_failure
                if blocked:
                    results.append((blocked, trace))
                    finished(index, config, blocked)
                    continue
                # Only a run with a model or environment process needs them (and run_scenario stand-ins may not take them).
                uses_process = uses_model_process(config) or config.get("environment_process") is not None
                extra = {"processes": processes} if uses_process else {}
                if hasattr(self, "environments"):
                    extra["environments"] = self.environments
                try:
                    results.append((run_scenario(config, trace=trace, **extra), trace))
                except StartupFailure as error:
                    failed_model = reference if error.role == "reference" else config["dut"]
                    if "matched_trial" in config and error.role != "environment" and failed_model != configs[0]["dut"]:
                        failed_reference, reference_failure = failed_model, error
                    else:
                        stopped = error
                    results.append((error, trace))
                except Exception as error:  # one broken scenario must not lose the others' results
                    results.append((error, trace))
                if cancel is not None and cancel.is_set() and isinstance(results[-1][0], Exception):
                    results[-1] = (ScenarioError(f"the run was cancelled by the user, which stopped this scenario's "
                                                 f"processes ({results[-1][0]})"), trace)
                finished(index, config, results[-1][0])
                if index == 0:  # the baseline run's processes are its own
                    processes.close_all()
            return results
        finally:
            finished_all.set()
            processes.finish()
            self.environment = processes.environment
            sys.stdout, sys.stderr = saved_streams
            for name, value in saved_env.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value

    def probe(self, spec, secrets=None):
        return probe_environment(spec, getattr(self.model_type, "environments", None))


def _record(data):
    data = dict(data)
    data["violations"] = [Violation(**v) for v in data["violations"]]
    return ResultRecord(**data)


def check_named_models(configs, runtime_name):
    """A model named only in this Python process cannot be loaded by a runtime in another process."""
    from .request import plugin_model_names

    known = CORE_MODELS | plugin_model_names()
    for config in configs:
        for field_name, spec in (("model", config.get("dut")), ("reference", (config.get("reference") or {}).get("dut"))):
            if isinstance(spec, str) and spec not in known:
                raise ValueError(
                    f"{field_name} '{spec}' was registered in this Python process, so the {runtime_name} runtime "
                    "cannot load it: use the local runtime, or ship the model in a model-type plugin's code"
                )


def parse_probe(stdout, what):
    """The worker's answer to a probe: what it saw, or ScenarioError with the reason."""
    try:
        data = json.loads(stdout)
    except ValueError as error:
        raise RuntimeFailure(f"{what} returned no probe result: {stdout[-500:]!r}") from error
    if "probe_error" in data:
        raise ScenarioError(data["probe_error"])
    return data["probe"]


def environment_runtime(name, environments=None):
    """What a runtime needs to probe an environment on its own: its image settings, as a model type carries them."""
    if environments is None:
        environments = ENVIRONMENTS if name in ENVIRONMENTS else load_environments()
    entry = environments.get(name, {})
    if is_program(entry) or not entry:
        raise ValueError(why_broken(environments, name) or f"unknown environment class '{name}'")
    settings = entry.get("docker")
    folder = entry.get("folder", REPO / "docker" / name if settings else DEFAULT_DOCKERFILE.parent)
    return SimpleNamespace(name=name, folder=folder, manifest={"runtime": {"docker": settings or {}}}, vulnerabilities={},
                           sha256=added_sha256(environments, name), environments=environments)


def parse_results(stdout, count, what):
    """The worker's output as (ResultRecord or ScenarioError, step log) per configuration."""
    try:
        results = json.loads(stdout)["results"]
    except (ValueError, KeyError, TypeError) as error:
        raise RuntimeFailure(f"{what} returned no results: {stdout[-500:]!r}") from error
    if len(results) != count:
        raise RuntimeFailure(f"{what} returned {len(results)} results for {count} scenarios")
    out = []
    for item in results:
        if "error" in item:
            out.append((ScenarioError(item["error"]), item["trace"]))
        else:
            out.append((_record(item["record"]), item["trace"]))
    return out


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

    @classmethod
    def check_settings(cls, settings):
        """A request may pick one of the plugin's image variants: {"name": "docker", "variant": "cpu"}."""
        unknown = set(settings or {}) - {"variant"}
        if unknown:
            raise ValueError(f"the docker runtime takes only 'variant', but the request gives {', '.join(sorted(unknown))}")
        if settings and not (isinstance(settings["variant"], str) and settings["variant"]):
            raise ValueError("the docker runtime's 'variant' must be the name of one of the plugin's image variants")

    def __init__(self, model_type, settings=None):
        super().__init__(model_type)
        self.check_settings(settings)
        docker = ((model_type.manifest.get("runtime") or {}).get("docker") or {}) if model_type else {}
        self.variant = (settings or {}).get("variant")
        if self.variant is not None:  # an image variant's settings go over the type's own
            variants = docker.get("variants") or {}
            if self.variant not in variants:
                raise ValueError(f"model type '{model_type.name}' has no image variant '{self.variant}' "
                                 f"(variants: {', '.join(sorted(variants)) or 'none'})")
            docker = dict(docker, **variants[self.variant])
        self.image = docker.get("image")
        self.network = bool(docker.get("network", False))
        self.gpus = bool(docker.get("gpus", False))  # e.g. headless rendering on an NVIDIA GPU
        self.timeout = docker.get("timeout", DEFAULT_TIMEOUT)
        self.dockerfile = model_type.folder / docker["dockerfile"] if docker.get("dockerfile") else None
        if self.image is None and self.dockerfile is None:
            self.dockerfile = DEFAULT_DOCKERFILE

    def describe(self):
        described = {"name": self.name, "image": self.image or self._built_tag()}
        if self.variant is not None:
            described["variant"] = self.variant
        return described

    def _built_tag(self):
        """The image's name and a tag that changes with what it is built from: for an added model type anything in its
        folder, since its Dockerfile may copy that in. Those of the built-in model types and simulators copy nothing."""
        if self.dockerfile == DEFAULT_DOCKERFILE:
            return f"robot-testbed-base:{hashlib.sha256(self.dockerfile.read_bytes()).hexdigest()[:12]}"
        digest = self.model_type.sha256 or hashlib.sha256(self.dockerfile.read_bytes()).hexdigest()
        return f"robot-testbed-{self.model_type.name}:{digest[:12]}"

    def _docker(self, *args, **kwargs):
        try:
            return subprocess.run(["docker", *args], capture_output=True, text=True, **kwargs)
        except FileNotFoundError as error:
            raise ValueError("the docker runtime needs the 'docker' command, which is not installed") from error

    def prepare(self, configs=()):
        check_named_models(configs, self.name)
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

    def command(self, configs, secret_names=()):
        image = self.image or self._built_tag()
        mounts = [f"type=bind,source={REPO},target={CONTAINER_REPO},readonly"]
        for path in sorted({p for config in configs for p in _model_paths(config)}):
            if "," in str(path):
                raise ValueError(f"the docker runtime cannot mount a model path with a comma: '{path}'")
            mounts.append(f"type=bind,source={path},target={path},readonly")
        args = ["run", "--rm", "-i"] + ([] if self.network else ["--network", "none"]) + (["--gpus", "all"] if self.gpus else [])
        for mount in mounts:
            args += ["--mount", mount]
        for name in sorted(secret_names):  # names only: docker takes each value from its own environment
            args += ["-e", name]
        return args + ["-w", CONTAINER_REPO, image, "python", "-m", "testbed.worker"]

    def _exchange(self, payload, configs, secrets):
        """Send the worker its input in one container; return what it printed."""
        secrets = secrets or {}
        env = dict(os.environ, **secrets) if secrets else None
        try:
            done = self._docker(*self.command(configs, secrets), input=json.dumps(payload), timeout=self.timeout, env=env)
        except subprocess.TimeoutExpired as error:
            raise RuntimeFailure(f"the docker run did not finish within {self.timeout} s") from error
        if done.returncode != 0:
            raise RuntimeFailure(f"the docker run failed: {done.stderr.strip()[-2000:]}")
        return done.stdout

    def run(self, configs, secrets=None):
        return parse_results(self._exchange(configs, configs, secrets), len(configs), "the docker run")

    def probe(self, spec, secrets=None):
        self.prepare([])
        return parse_probe(self._exchange({"probe": spec}, [], secrets), "the docker run")


RUNTIMES = {"local": LocalRuntime, "docker": DockerRuntime}
DEFAULT_RUNTIME = "docker"


def runtime_name_and_settings(spec):
    """A request's `runtime` field (text, or an object with 'name' and settings) as (name, settings)."""
    if isinstance(spec, str):
        return spec, {}
    if isinstance(spec, dict) and isinstance(spec.get("name"), str):
        return spec["name"], {key: value for key, value in spec.items() if key != "name"}
    raise ValueError("request field 'runtime' must be a runtime name, or an object with a 'name' and its settings")


def register_runtime(name, runtime_class):
    """Make a runtime available to requests under `name`."""
    if name in RUNTIMES and RUNTIMES[name] is not runtime_class:
        raise ValueError(f"runtime '{name}' is already registered")
    RUNTIMES[name] = runtime_class


from .ssh import SSHRuntime  # noqa: E402  (it builds on the classes above)

RUNTIMES["ssh"] = SSHRuntime

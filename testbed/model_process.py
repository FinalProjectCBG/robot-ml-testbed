"""The model under test as a model process (ADR 0006).

A model record with a `launch_recipe` names a model that runs as its own program:

    {"path": "models/bc_policy.npz",            # what is hashed: the model's identity
     "launch_recipe": {"setup": ["module load cuda"],   # shell lines run first (optional)
                       "start": "python model_wrapper.py my_model.py",
                       "resources": {...}},              # for a scheduler (optional)
     "time_limits": {"start_up": 60, "step": 2, "scenario": 600}}  # seconds; required, no defaults

The testbed starts it with the setup lines and the start command in one shell, and the two
exchange one JSON object per line over its standard input and output: `hello` (answered
when the model is ready), `reset`, `observe` (observation in, action out) and `close`.
Any model type runs so: the observation follows the type's declared inputs, camera frames
travel as PNG images, and a planner's observation is its request and its action the plan
(testbed/model_wrapper.py).
What the model prints to standard error is kept in a file (see testbed/processes.py).
"""
import os
import time

from .adapters import MODEL_SPEC_TEXT_FIELDS
from .model_wrapper import encode_value
from .plugins import FaultFailure
from .processes import JsonLinesProcess, ProcessFailure, StartupFailure, check_recipe, check_time_limits

KIND = "model-process"
RECORD_FIELDS = ("path", "launch_recipe", "time_limits", *MODEL_SPEC_TEXT_FIELDS)
TIME_LIMITS = ("start_up", "step", "scenario")
# Where a model on a remote machine lives and where its runs write (testbed/remote_runs.py).
REMOTE_FIELDS = ("machine", "output_folder")

ModelProcessFailure = ProcessFailure  # a model or environment process broke
__all__ = ["KIND", "ModelProcess", "ModelProcessFailure", "PlanningModelProcess", "StartupFailure",
           "check_process_spec", "is_model_process", "start_model_process", "uses_model_process"]


def is_model_process(spec):
    return isinstance(spec, dict) and "launch_recipe" in spec


def uses_model_process(config):
    """Whether a scenario configuration runs a model process (as the model or its reference)."""
    return is_model_process(config.get("dut")) or is_model_process((config.get("reference") or {}).get("dut"))


def check_process_spec(spec):
    """Raise ValueError if a model-process record is incomplete."""
    unknown = set(spec) - set(RECORD_FIELDS) - set(REMOTE_FIELDS)
    if unknown:
        raise ValueError(f"a model process's record has unknown fields: {', '.join(sorted(unknown))}")
    remote = "machine" in spec
    if remote:  # it lives on a remote machine and is read there in place: its path is checked there
        if not (isinstance(spec["machine"], str) and spec["machine"]):
            raise ValueError("'machine' must name the registered remote machine the model lives on")
        if not (isinstance(spec.get("path"), str) and spec["path"].startswith("/")):
            raise ValueError("a remote model's 'path' must be an absolute path on its machine")
        output = spec.get("output_folder")
        if not (isinstance(output, str) and output.startswith("/") and output.rstrip("/")):
            raise ValueError("a remote model needs an 'output_folder': an absolute path on its machine, where each "
                             "run writes its own folder")
    elif "output_folder" in spec:
        raise ValueError("'output_folder' is for a model on a remote machine ('machine')")
    elif not (isinstance(spec.get("path"), str) and os.path.exists(spec["path"])):
        raise ValueError(f"model file not found: '{spec.get('path')}'")
    check_recipe(spec["launch_recipe"])
    limits = spec.get("time_limits")
    if remote and isinstance(limits, dict) and "job_wall_time" in limits:  # asked of a scheduler (only with one)
        value = limits["job_wall_time"]
        if not (isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0):
            raise ValueError("'time_limits.job_wall_time' must be a positive number of seconds")
        limits = {key: value for key, value in limits.items() if key != "job_wall_time"}
    check_time_limits(limits, TIME_LIMITS, "a model process")


class ModelProcess(JsonLinesProcess):
    """One running model process, used like an in-process model: reset(), act(), close()."""

    what = "the model process"

    def __init__(self, spec, stderr_path, redact=None, on_spawn=None):
        self.limits = spec["time_limits"]
        self._deadline = None
        super().__init__(spec["launch_recipe"], self.limits["start_up"], stderr_path, redact, on_spawn=on_spawn)

    def _within_limits(self, message):
        """Ask within the step limit and what is left of the scenario limit (counted from `reset`)."""
        left = None if self._deadline is None else self._deadline - time.monotonic()
        if left is not None and left <= 0:
            self._kill()
            raise ProcessFailure(f"the scenario did not finish within its scenario limit of {self.limits['scenario']} s")
        if left is not None and left < self.limits["step"]:
            return self._ask(message, left, "scenario", self.limits["scenario"])
        return self._ask(message, self.limits["step"], "step")

    def reset(self):
        """Start a scenario: its scenario limit counts from here (the start-up limit covered starting)."""
        self._deadline = time.monotonic() + self.limits["scenario"]
        self._within_limits({"kind": "reset"})

    def act(self, observation):
        """The model's action for `observation`; its camera frames travel as PNG images (testbed/model_wrapper.py)."""
        try:
            response = self._within_limits({"kind": "observe", "observation": encode_value(observation)})
        except (TypeError, ValueError, OverflowError, RecursionError) as error:
            # A simulator or test plugin can supply a value that cannot travel in a JSON line.
            raise FaultFailure("Could not encode the observation for the model process.") from error
        self.intermediate_outputs = response.get("intermediate_outputs")
        self.chunk = response.get("chunk")
        return response["action"]


class PlanningModelProcess(ModelProcess):
    """A planner as a model process: its observation is the planner's request, its action the plan."""

    def plan(self, request):
        return self.act(request)


def start_model_process(output):
    """How to start a model process whose model type outputs `output` ("plan" for a planner)."""
    return PlanningModelProcess if output == "plan" else ModelProcess

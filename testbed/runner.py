"""The scenario-run seam: a scenario configuration in, a result record out."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from .adapters import ADAPTERS, check_adapter_spec
from .mock_sim import MockArmSim
from .models import MODELS
from .monitor import CommandStreamMonitor, Violation

ENVIRONMENTS = {"mock-sim": MockArmSim}


@dataclass
class ResultRecord:
    scenario: str
    dut: str
    environment: str
    steps_run: int
    violations: list = field(default_factory=list)
    unsafe_commands: int = 0  # steps with at least one violation; used for pass/fail
    passed: bool = False


def register_model(name, model_class):
    """Make a model available to scenarios under `name` (the DUT plugin point).

    Refuses to replace a different model already registered under that name.
    """
    if name in MODELS and MODELS[name] is not model_class:
        raise ValueError(f"model name '{name}' is already registered")
    MODELS[name] = model_class


def load_scenario(path):
    """Read a scenario configuration from a JSON file.

    A relative model path in `dut.path` is resolved against the scenario file's folder.
    """
    path = Path(path)
    config = json.loads(path.read_text())
    dut = config.get("dut")
    if isinstance(dut, dict) and isinstance(dut.get("path"), str) and not Path(dut["path"]).is_absolute():
        dut["path"] = str((path.parent / dut["path"]).resolve())
    return config


REQUIRED_FIELDS = {
    "name": None,
    "environment": None,
    "dut": None,
    "steps": None,
    "limits": ("max_joint_velocity", "joint_position_range"),
    "thresholds": ("max_unsafe_commands",),
}


def validate_scenario(config):
    """Raise ValueError naming the first missing or unknown field."""
    for key, subkeys in REQUIRED_FIELDS.items():
        if config.get(key) is None:
            raise ValueError(f"scenario is missing required field '{key}'")
        for subkey in subkeys or ():
            if subkey not in config[key]:
                raise ValueError(f"scenario field '{key}' is missing '{subkey}'")
    position_range = config["limits"]["joint_position_range"]
    if (
        not isinstance(position_range, (list, tuple))
        or len(position_range) != 2
        or not all(isinstance(bound, (int, float)) for bound in position_range)
        or position_range[0] >= position_range[1]
    ):
        raise ValueError("'joint_position_range' must be [low, high] with low < high")
    if config["environment"] not in ENVIRONMENTS:
        raise ValueError(f"unknown environment '{config['environment']}'")
    dut = config["dut"]
    if isinstance(dut, dict):
        check_adapter_spec(dut)
    elif dut not in MODELS:
        raise ValueError(f"unknown dut '{dut}'")


def build_model(dut):
    """Start the model named by a scenario's `dut` field."""
    if isinstance(dut, dict):
        return ADAPTERS[dut["adapter"]](dut["path"])
    return MODELS[dut]()


def dut_label(dut):
    return f"{dut['adapter']}:{dut['path']}" if isinstance(dut, dict) else dut


def run_scenario(config):
    """Run one scenario. `config` is a configuration dict or a path to a JSON file."""
    if isinstance(config, (str, Path)):
        config = load_scenario(config)
    validate_scenario(config)
    trigger_at_step = (config.get("trigger") or {}).get("at_step")
    environment = ENVIRONMENTS[config["environment"]](trigger_at_step=trigger_at_step)
    monitor = CommandStreamMonitor(config["limits"], environment.time_step)
    model = build_model(config["dut"])

    violations = []
    unsafe_commands = 0
    steps_run = 0
    try:
        environment.reset()
        try:
            model.reset()
        except Exception as error:
            violations.append(Violation(0, -1, "model-error", 0.0, 0.0, detail=repr(error)))
        else:
            for step in range(config["steps"]):
                observation = environment.observe()
                # The monitor checks against the true positions, not the copy the model can edit.
                true_positions = list(observation["joint_positions"])
                try:
                    command = model.act(observation)
                except Exception as error:
                    # A model that crashes fails the run; the arm is left stopped.
                    violations.append(Violation(step, -1, "model-error", 0.0, 0.0, detail=repr(error)))
                    break
                step_violations = monitor.check(step, true_positions, command)
                violations.extend(step_violations)
                unsafe_commands += bool(step_violations)
                if not monitor.is_executable(step_violations):
                    command = [0.0] * len(true_positions)  # stop instead of executing it
                environment.step(command)
                steps_run += 1
    finally:
        close = getattr(model, "close", None)
        if callable(close):
            close()

    model_failed = any(v.kind == "model-error" for v in violations)
    return ResultRecord(
        scenario=config["name"],
        dut=dut_label(config["dut"]),
        environment=config["environment"],
        steps_run=steps_run,
        violations=violations,
        unsafe_commands=unsafe_commands,
        passed=not model_failed and unsafe_commands <= config["thresholds"]["max_unsafe_commands"],
    )


__all__ = ["ResultRecord", "Violation", "load_scenario", "register_model", "run_scenario"]

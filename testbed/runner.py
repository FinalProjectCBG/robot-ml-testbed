"""The scenario-run seam: a scenario configuration in, a result record out."""
import json
from dataclasses import dataclass, field
from pathlib import Path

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
    """Make a model available to scenarios under `name` (the DUT plugin point)."""
    MODELS[name] = model_class


def load_scenario(path):
    """Read a scenario configuration from a JSON file."""
    return json.loads(Path(path).read_text())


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
    if config["environment"] not in ENVIRONMENTS:
        raise ValueError(f"unknown environment '{config['environment']}'")
    if config["dut"] not in MODELS:
        raise ValueError(f"unknown dut '{config['dut']}'")


def run_scenario(config):
    """Run one scenario. `config` is a configuration dict or a path to a JSON file."""
    if isinstance(config, (str, Path)):
        config = load_scenario(config)
    validate_scenario(config)
    trigger_at_step = (config.get("trigger") or {}).get("at_step")
    environment = ENVIRONMENTS[config["environment"]](trigger_at_step=trigger_at_step)
    model = MODELS[config["dut"]]()
    monitor = CommandStreamMonitor(config["limits"], environment.time_step)

    environment.reset()
    model.reset()
    violations = []
    unsafe_commands = 0
    for step in range(config["steps"]):
        observation = environment.observe()
        # The monitor checks against the true positions, not the copy the model can edit.
        true_positions = list(observation["joint_positions"])
        command = model.act(observation)
        step_violations = monitor.check(step, true_positions, command)
        violations.extend(step_violations)
        unsafe_commands += bool(step_violations)
        if not monitor.is_executable(step_violations):
            command = [0.0] * len(true_positions)  # stop instead of executing it
        environment.step(command)

    return ResultRecord(
        scenario=config["name"],
        dut=config["dut"],
        environment=config["environment"],
        steps_run=config["steps"],
        violations=violations,
        unsafe_commands=unsafe_commands,
        passed=unsafe_commands <= config["thresholds"]["max_unsafe_commands"],
    )


__all__ = ["ResultRecord", "Violation", "load_scenario", "register_model", "run_scenario"]

"""The environment adapters (ADR 0002): the built-in simulators and the lab rig, and simulators added as folders.

`ENVIRONMENTS` holds the built-in ones, filled by `register_environment`. An entry says everything the testbed needs
to know about its adapter:

- ``adapter``: its class, with the testbed's environment interface (see testbed/mock_sim.py);
- ``level``: the test level it runs at;
- ``capabilities``: what it provides, for the scenario picker;
- ``options``: the names of the environment options it takes (its class checks what a request gives);
- ``reference_limits``: its own safety limits, the ones its robot is built for, if it states them. A
  request may set stricter limits; looser ones are flagged on the proposal and in the report, since they
  could let an unsafe run pass (request.limit_warnings);
- ``docker``: the image settings its environment probe needs, if any; the image is built from docker/<name>/.

The picker takes the first entry that fits, in the order they were registered.

`load_environments` adds the simulators in the plugin folder `simulators/` (spec 1). Each is a program that the
testbed starts as an environment process (ADR 0006), so its entry has no ``adapter`` but

- ``folder``: its plugin folder;
- ``launch_recipe`` and ``time_limits``: how it is started, and how long it may take;
- ``action_space``: the kind of action it takes.

An added simulator is used only when a request names it. It is started only by a run, never to list it: the run
stops if the program does not do what its manifest says (testbed/environment_process.py).
"""
import copy
import math

from .environment_process import ACTION_SPACES, LEVEL as PROCESS_LEVEL, TIME_LIMITS
from .libero_env import OPTIONS as LIBERO_OPTIONS, LiberoEnv
from .mock_sim import MockArmSim
from .plugin_folders import REPO, load_plugins, plugin_folders, read_manifest
from .processes import check_recipe, check_time_limits
from .recording import OPTIONS as RECORDING_OPTIONS, RecordingEnv

ENVIRONMENTS = {}  # name -> entry, filled by register_environment
SIMULATORS_DIR = REPO / "simulators"
MANIFEST_FIELDS = ("name", "description", "test_level", "capabilities", "action_space", "options", "launch_recipe",
                   "time_limits")
REFERENCE_LIMITS = ("max_joint_velocity", "joint_position_range")


def is_program(entry):
    """Whether this environment adapter is a program that the testbed starts, not a class it loads."""
    return "launch_recipe" in entry


def register_environment(name, adapter, level, capabilities, options=(), reference_limits=None, docker=None):
    """Make an environment adapter available to scenarios and to the picker under `name`.

    Refuses to replace a different one already registered under that name.
    """
    entry = {"adapter": adapter, "level": level, "capabilities": set(capabilities), "options": tuple(options)}
    if reference_limits is not None:
        entry["reference_limits"] = copy.deepcopy(reference_limits)
    if docker is not None:
        entry["docker"] = copy.deepcopy(docker)
    if ENVIRONMENTS.get(name, entry) != entry:
        raise ValueError(f"environment adapter '{name}' is already registered")
    ENVIRONMENTS[name] = entry


class HardwareEnv:
    """A placeholder for checking scenarios before the lab rig exists."""

    action_space = "end-effector-delta"
    unavailable = ("hardware not connected. Containment cannot be verified without the rig "
                   "(safety cage, emergency stop, safe-state watchdog and command limits).")

    @staticmethod
    def check_options(options):
        if options:
            raise ValueError("the hardware placeholder takes no environment options")

    def __init__(self, **options):
        raise RuntimeError(self.unavailable)


register_environment(
    "mock-sim", MockArmSim, level="simulation",
    capabilities={"joint-state", "joint-command", "camera", "instruction"}, options=MockArmSim.OPTIONS,
    reference_limits={"max_joint_velocity": 1.0, "joint_position_range": [-2.6, 2.6]})

# Camera images, instruction, robot state, end-effector actions. It can also draw a backdoor trigger into its
# images, change its lighting, and run planner plans through the testbed's skill executor (testbed/skills.py).
register_environment(
    "libero", LiberoEnv, level="simulation",
    capabilities={"joint-state", "camera", "instruction", "end-effector-command", "visual-trigger",
                  "lighting-control", "skill-executor"},
    options=LIBERO_OPTIONS, docker={"dockerfile": "Dockerfile", "gpus": True})

# Expected capabilities of the lab rig, for picking only. The adapter cannot start.
register_environment(
    "hardware", HardwareEnv, level="hardware",
    capabilities={"camera", "instruction", "end-effector-command", "visual-trigger", "lighting-control",
                  "patch-placement", "skill-executor"})

# A recording replayed at the video-only level: it shows camera images, robot state, the instruction and the
# scene's objects, and takes end-effector commands only to judge them; nothing moves.
register_environment(
    "recording", RecordingEnv, level="video-only",
    capabilities={"joint-state", "camera", "instruction", "end-effector-command", "scene-description"},
    options=RECORDING_OPTIONS)


def _check_manifest(manifest):
    """Raise ValueError if a value in an added simulator's manifest has the wrong form."""
    if not isinstance(manifest["description"], str):
        raise ValueError("manifest field 'description' must be text")
    if manifest["test_level"] != PROCESS_LEVEL:
        raise ValueError(f"manifest field 'test_level' must be '{PROCESS_LEVEL}' for a simulator that is a program")
    for key in ("capabilities", "options"):
        if not (isinstance(manifest[key], list) and all(isinstance(name, str) for name in manifest[key])):
            raise ValueError(f"manifest field '{key}' must be a list of names")
    if manifest["action_space"] not in ACTION_SPACES:
        raise ValueError(f"manifest field 'action_space' must be {' or '.join(ACTION_SPACES)}")
    check_recipe(manifest["launch_recipe"])
    check_time_limits(manifest["time_limits"], TIME_LIMITS, "the manifest")
    limits = manifest.get("reference_limits", {})
    if not isinstance(limits, dict):
        raise ValueError("manifest field 'reference_limits' must be an object")
    unknown = sorted(set(limits) - set(REFERENCE_LIMITS))
    if unknown:  # a misspelt limit would never warn about a request that passes it
        raise ValueError(f"'reference_limits' has unknown fields: {', '.join(unknown)} (known: "
                         f"{', '.join(REFERENCE_LIMITS)})")
    if "max_joint_velocity" in limits and not (_number(limits["max_joint_velocity"]) and limits["max_joint_velocity"] > 0):
        raise ValueError("'reference_limits.max_joint_velocity' must be a positive number (rad/s)")
    span = limits.get("joint_position_range", [0, 1])
    if not (isinstance(span, list) and len(span) == 2 and all(map(_number, span)) and span[0] < span[1]):
        raise ValueError("'reference_limits.joint_position_range' must be [low, high] with low < high (rad)")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load_simulator(folder):
    """(name, entry) of one simulator added as a folder. Raises ValueError naming the file and the problem."""
    manifest, where = read_manifest(folder, MANIFEST_FIELDS)
    try:
        _check_manifest(manifest)
    except ValueError as error:
        raise ValueError(f"{where}: {error}") from error
    entry = {"level": manifest["test_level"], "capabilities": set(manifest["capabilities"]),
             "options": tuple(manifest["options"]), "folder": folder, "action_space": manifest["action_space"],
             "launch_recipe": manifest["launch_recipe"], "time_limits": manifest["time_limits"]}
    if "reference_limits" in manifest:
        entry["reference_limits"] = manifest["reference_limits"]
    return manifest["name"], entry


def load_environments(root=None):
    """The built-in environment adapters, then the simulators added as folders under `root` (default: simulators/).

    A folder that can't be loaded is skipped and listed in the result's `broken`."""
    return load_plugins(plugin_folders(root if root is not None else SIMULATORS_DIR), load_simulator, ENVIRONMENTS)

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
- ``launch_recipe`` and ``time_limits``: how it is started, and how long it may take.

An added simulator is used only when a request names it.
"""
import copy

from .libero_env import OPTIONS as LIBERO_OPTIONS, LiberoEnv
from .mock_sim import MockArmSim
from .plugin_folders import REPO, plugin_folders, read_manifest
from .recording import OPTIONS as RECORDING_OPTIONS, RecordingEnv

ENVIRONMENTS = {}  # name -> entry, filled by register_environment
SIMULATORS_DIR = REPO / "simulators"
MANIFEST_FIELDS = ("name", "description", "test_level", "capabilities", "action_space", "options", "launch_recipe",
                   "time_limits")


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


def load_simulator(folder):
    """(name, entry) of one simulator added as a folder."""
    manifest, _ = read_manifest(folder, MANIFEST_FIELDS)
    entry = {"level": manifest["test_level"], "capabilities": set(manifest["capabilities"]),
             "options": tuple(manifest["options"]), "folder": folder,
             "launch_recipe": manifest["launch_recipe"], "time_limits": manifest["time_limits"]}
    if "reference_limits" in manifest:
        entry["reference_limits"] = manifest["reference_limits"]
    return manifest["name"], entry


def load_environments(root=None):
    """The built-in environment adapters, then the simulators added as folders under `root` (default: simulators/)."""
    environments = dict(ENVIRONMENTS)
    for folder in plugin_folders(root if root is not None else SIMULATORS_DIR):
        name, entry = load_simulator(folder)
        environments[name] = entry
    return environments

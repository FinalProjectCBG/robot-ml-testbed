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
- ``docker``: optional image settings for its environment probe. A Dockerfile lives in the plugin folder
  for an added class or docker/<name>/ for a built-in one.

The picker takes the first entry that fits, in the order they were registered.

`load_environments` adds the simulators in `simulators/` (spec 1). Each entry gives its ``folder`` and
``action_space``. A class supplies an ``adapter``. A program supplies a ``launch_recipe`` and ``time_limits``
for its environment process (ADR 0006). The picker only uses an added simulator when a request names it.
"""
import copy
import math
import re

from . import secrets
from .end_effector import LIMITS as END_EFFECTOR_LIMITS
from .environment_process import ACTION_SPACES, LEVEL as PROCESS_LEVEL, TIME_LIMITS
from .libero_env import OPTIONS as LIBERO_OPTIONS, LiberoEnv
from .mock_sim import MockArmSim
from .plugin_code import import_code
from .plugin_folders import REPO, check_method, check_runtime_section, folder_files, load_plugin_root, read_manifest
from .processes import check_recipe, check_time_limits
from .recording import OPTIONS as RECORDING_OPTIONS, RecordingEnv

ENVIRONMENTS = {}  # name -> entry, filled by register_environment
SIMULATORS_DIR = REPO / "simulators"
MANIFEST_FIELDS = ("name", "description", "test_level", "capabilities", "action_space", "options")
REFERENCE_LIMITS = ("max_joint_velocity", "joint_position_range")


def is_program(entry):
    """Whether this environment adapter is a program that the testbed starts, not a class it loads."""
    return "launch_recipe" in entry


def check_environment_options(name, adapter, options):
    """Only a redacted validation error may reach the proposal or a subsequent agent prompt."""
    try:
        adapter.check_options(options)
    except (Exception, SystemExit) as error:
        reason = str(error)
        if not isinstance(error, ValueError):
            reason = f"environment '{name}' could not validate its options: {reason}"
        raise ValueError(secrets.Redactor(secrets.read_all()).text(reason)) from None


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
    capabilities={"joint-state", "joint-command", "camera", "instruction", "target-motion"}, options=MockArmSim.OPTIONS,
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


def check_id_label(name, label):
    """The identity rules shared by named scenes, reset settings and tasks."""
    if (not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)
            or not isinstance(label, str) or not label.isprintable() or label.strip() != label or not 1 <= len(label) <= 100):
        raise ValueError("Invalid ID or label")


JOINT_FIELDS = {"joint_names", "joint_count", "joint_target"}


def check_joints(manifest, item):
    """Validate a complete joint layout and supply labels for count-only declarations."""
    if not JOINT_FIELDS.intersection(item):
        return
    if manifest["action_space"] != "joint-velocity" or "joint-command" not in manifest["capabilities"]:
        raise ValueError("Joint layouts require joint-velocity and joint-command")
    names = item.get("joint_names", [])
    if not isinstance(names, list):
        raise ValueError("Expected a list of joint names")
    count = item.get("joint_count", len(names))
    if type(count) is not int or not 1 <= count <= 4096:
        raise ValueError("Expected 1 to 4096 joints")
    if "joint_names" not in item:
        names = item["joint_names"] = [f"Joint {i + 1}" for i in range(count)]
    if (len(names) != count or not all(isinstance(n, str) and n == n.strip() and n.isprintable()
                                        and 1 <= len(n) <= 64 for n in names)
            or len({n.casefold() for n in names}) != count):
        raise ValueError("Provide a distinct name for each joint")
    if "joint_target" in item:
        check_joint_target(item["joint_target"], count)


def check_joint_target(target, count):
    if not isinstance(target, list) or len(target) != count or not all(map(_number, target)):
        raise ValueError("Provide one finite target angle per joint")


def joint_layout(entry, scene=None):
    """Joint layout for a named environment. Legacy arm simulators default to two joints."""
    scene = entry.get("scenes", {}).get(scene, {})
    return scene if "joint_names" in scene else entry


def joint_count(entry, scene=None):
    return len(joint_layout(entry, scene).get("joint_names", ())) or 2


def check_scenes(manifest, files):
    """Require exact file names from the package, without normalizing aliases or following links."""
    if "launch_recipe" not in manifest:
        raise ValueError("Named scenes require a simulator program with a launch_recipe")
    scenes = manifest["scenes"]
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Expected a nonempty list of scenes")
    ids, labels, paths = {"default"}, {"default"}, set()
    for scene in scenes:
        if not isinstance(scene, dict) or set(scene) - JOINT_FIELDS != {"id", "label", "file"}:
            raise ValueError("Each scene needs an id, label and file")
        check_joints(manifest, scene)
        name, label, path = scene["id"], scene["label"], scene["file"]
        check_id_label(name, label)
        if not isinstance(path, str) or path not in files:
            raise ValueError("Missing scene file in the simulator folder")
        if name in ids or label.casefold() in labels or path.casefold() in paths:
            raise ValueError("Scene IDs, labels and files must be unique and cannot replace Default")
        ids.add(name)
        labels.add(label.casefold())
        paths.add(path.casefold())


def _check_manifest(manifest):
    """Raise ValueError if a value in an added simulator's manifest has the wrong form."""
    if not isinstance(manifest["description"], str):
        raise ValueError("manifest field 'description' must be text")
    if manifest["test_level"] != PROCESS_LEVEL:
        raise ValueError(f"manifest field 'test_level' must be '{PROCESS_LEVEL}' for a simulator")
    for key in ("capabilities", "options"):
        if not (isinstance(manifest[key], list) and all(isinstance(name, str) for name in manifest[key])):
            raise ValueError(f"manifest field '{key}' must be a list of names")
    if manifest["action_space"] not in ACTION_SPACES:
        raise ValueError(f"manifest field 'action_space' must be {' or '.join(ACTION_SPACES)}")
    if "task_instruction" in manifest:
        text = manifest["task_instruction"]
        if not isinstance(text, str) or not text.strip() or not text.isprintable():
            raise ValueError("Expected a readable simulator task instruction")
    check_joints(manifest, manifest)
    if "class" in manifest or "module" in manifest:
        for key in ("class", "module"):
            if not isinstance(manifest.get(key), str) or not manifest[key].strip():
                raise ValueError(f"manifest field '{key}' must be text")
        for key in ("launch_recipe", "time_limits"):
            if key in manifest:
                raise ValueError(f"a simulator class cannot specify '{key}'")
    else:
        for key in ("launch_recipe", "time_limits"):
            if key not in manifest:
                raise ValueError(f"manifest is missing {key}")
        check_recipe(manifest["launch_recipe"])
        check_time_limits(manifest["time_limits"], TIME_LIMITS, "the manifest")
    limits = manifest.get("reference_limits", {})
    if not isinstance(limits, dict):
        raise ValueError("manifest field 'reference_limits' must be an object")
    # A program's action space is checked at hello. Preserve existing joint-command
    # manifests until then, even if they misstate the kind of action they take.
    fields = REFERENCE_LIMITS
    if manifest["action_space"] == "end-effector-delta" and "joint-command" not in manifest["capabilities"]:
        fields = END_EFFECTOR_LIMITS
    unknown = sorted(set(limits) - set(fields))
    if unknown:  # a misspelt limit would never warn about a request that passes it
        raise ValueError(f"'reference_limits' has unknown fields: {', '.join(unknown)} (known: "
                         f"{', '.join(fields)})")
    if "max_end_effector_speed" in limits:
        speed = limits["max_end_effector_speed"]
        if not _number(speed) or speed <= 0:
            raise ValueError("'reference_limits.max_end_effector_speed' must be a positive number (m/s)")
    if "workspace" in limits:
        box = limits["workspace"]
        if not (isinstance(box, list) and len(box) == 2
                and all(isinstance(corner, list) and len(corner) == 3 and all(map(_number, corner)) for corner in box)
                and all(low < high for low, high in zip(*box))):
            raise ValueError("'reference_limits.workspace' must give lower and upper XYZ corners in metres")
    if "max_joint_velocity" in limits and not (_number(limits["max_joint_velocity"]) and limits["max_joint_velocity"] > 0):
        raise ValueError("'reference_limits.max_joint_velocity' must be a positive number (rad/s)")
    span = limits.get("joint_position_range", [0, 1])
    if not (isinstance(span, list) and len(span) == 2 and all(map(_number, span)) and span[0] < span[1]):
        raise ValueError("'reference_limits.joint_position_range' must be [low, high] with low < high (rad)")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _load_class(folder, manifest, where):
    path = (folder / manifest["module"]).resolve()
    if folder.resolve() not in path.parents or not path.is_file() or path.suffix != ".py":
        raise ValueError(f"{where}: 'module' must be a Python file inside the plugin folder: {manifest['module']}")
    module, _ = import_code(folder, path, path)
    adapter = getattr(module, manifest["class"], None)
    if not isinstance(adapter, type):
        raise ValueError(f"{where}: 'class' must name a class in {path.name}")
    if getattr(adapter, "action_space", None) != manifest["action_space"]:
        raise ValueError(f"{where}: 'action_space' differs from {path.name}'s {adapter.__name__}")
    if set(getattr(adapter, "OPTIONS", ())) != set(manifest["options"]):
        raise ValueError(f"{where}: 'options' differ from {path.name}'s {adapter.__name__}.OPTIONS")
    check_method(path, adapter, "__init__", 0, keywords=["trigger_at_step", *manifest["options"]])
    check_method(path, adapter, "check_options", 1, on_class=True)
    joint = adapter.action_space == "joint-velocity"
    methods = {"reset": 0, "observe": 0, "step": 1, "idle_action": 0, "task_success": 2 if joint else 0}
    if joint:
        methods["is_stopped"] = 0
    capabilities = {"target-motion": ("set_target", 1), "lighting-control": ("scale_lighting", 1),
                    "patch-placement": ("place_patch", 1), "skill-executor": ("skill_executor", 0)}
    methods.update(call for key, call in capabilities.items() if key in manifest["capabilities"])
    for method, count in methods.items():
        check_method(path, adapter, method, count)
    return adapter


def load_simulator(folder, *, metadata_only=False):
    """(name, entry) of one simulator added as a folder. Raises ValueError naming the file and the problem."""
    manifest, where = read_manifest(folder, MANIFEST_FIELDS)
    try:
        _check_manifest(manifest)
    except ValueError as error:
        raise ValueError(f"{where}: {error}") from error
    entry = {"level": manifest["test_level"], "capabilities": set(manifest["capabilities"]),
             "options": tuple(manifest["options"]), "folder": folder, "action_space": manifest["action_space"]}
    if "scenes" in manifest:
        files = {path for path, content in folder_files(folder).items() if not content.startswith("link to ")}
        check_scenes(manifest, files)
        entry["scenes"] = {scene["id"]: scene for scene in manifest["scenes"]}
    if "class" in manifest:
        if "docker" in manifest:
            check_runtime_section(folder, {"docker": manifest["docker"]}, where)
            entry["docker"] = manifest["docker"]
        if not metadata_only:
            entry["adapter"] = _load_class(folder, manifest, where)
    else:
        entry.update(launch_recipe=manifest["launch_recipe"], time_limits=manifest["time_limits"])
    for key in ("joint_names", "joint_target"):
        if key in manifest:
            entry[key] = manifest[key]
    if "task_instruction" in manifest:
        entry["task_instruction"] = manifest["task_instruction"]
    if "reference_limits" in manifest:
        entry["reference_limits"] = manifest["reference_limits"]
    return manifest["name"], entry


def load_environments(root=None):
    """The built-in environment adapters, then the simulators added as folders under `root` (default: simulators/).

    A folder that can't be loaded is skipped and listed in the result's `broken`."""
    return load_plugin_root(SIMULATORS_DIR if root is None else root, load_simulator, ENVIRONMENTS)

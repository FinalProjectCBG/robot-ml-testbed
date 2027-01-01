"""Named environments for model tests on the private website."""
import math
import os
import re
from pathlib import Path
import tempfile

from . import environments
from .mock_sim import MockArmSim
from .plugin_ui import RequestError, shared_catalog_root
from .plugin_uploads import digest, publication, record


def _root(kind):
    folder = "task_definitions" if kind == "task" else "environment_presets"
    return (shared_catalog_root.get() or environments.SIMULATORS_DIR.parent) / folder


def definitions(kind):
    for path in sorted(_root(kind).glob("*.json")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            source = path.read_bytes().decode("utf-8")
            if digest({kind + ".json": source}) == path.stem:
                yield dict(record(source), revision=path.stem)
        except (OSError, ValueError):
            continue


def workspace_environments():
    if shared_catalog_root.get() is None:
        return environments.load_environments()
    from .plugin_folders import load_plugin_root

    def declared(folder):
        return environments.load_simulator(folder, metadata_only=True)

    def reviewed(folder):
        if folder.is_symlink() or not re.fullmatch("upload-[0-9a-f]{64}", folder.name):
            raise ValueError("Expected a reviewed simulator")
        return declared(folder)

    catalog = load_plugin_root(environments.SIMULATORS_DIR, declared, environments.ENVIRONMENTS)
    combined = load_plugin_root(shared_catalog_root.get() / "simulators", reviewed, catalog)
    combined.added.update(catalog.added)
    return combined


def presets(catalog, model_type="control-policy"):
    """Only show simulators providing the model's required capabilities."""
    from .request import MODEL_TYPES_DIR, load_model_types
    from .plugin_folders import read_manifest

    kinds = (model_type,) if model_type else ("control-policy", "vla", "llm-planner")
    if shared_catalog_root.get() is not None:
        required = [set(read_manifest(MODEL_TYPES_DIR / kind, ("required_capabilities",))[0]["required_capabilities"])
                    for kind in kinds]
    else:
        models = load_model_types(skip_broken=True)
        required = [set(models[kind].manifest["required_capabilities"]) for kind in kinds if kind in models]
    choices = {name: {"default": {"id": "default", "label": "Default", "simulator": name, "options": {}}}
               for name, entry in catalog.items()
               if entry["level"] == "simulation" and any(needs <= entry["capabilities"] for needs in required)}
    for name, available in choices.items():
        for scene in catalog[name].get("scenes", {}).values():
            _, files = catalog.added[name]
            available[scene["id"]] = {"id": scene["id"], "label": scene["label"], "simulator": name,
                                      "options": {}, "scene_sha256": files[scene["file"]]}
    for item in definitions("environment"):
        if item["simulator"] in choices:
            choices[item["simulator"]][item["id"]] = item
    for name, available in choices.items():
        entry = catalog[name]
        for item in available.values():
            layout = environments.joint_layout(entry, item["id"])
            if "joint_names" in layout:
                item.update(joint_names=layout["joint_names"], joint_count=len(layout["joint_names"]),
                            instruction=entry.get("task_instruction"))
                target = item["options"].get("target", layout.get("joint_target"))
                if target is not None:
                    item["joint_target"] = target
    return choices


def model_mismatch(preset, joints):
    expected = preset.get("joint_count", 2)
    if joints and joints != expected:
        return f'{preset["label"]} needs {expected} joints. This control policy commands {joints}.'


def simulator_catalog(model_type="control-policy", required_inputs=(), joint_count=None):
    catalog = workspace_environments()
    def choice(item):
        fields = ("id", "label", "joint_count", "joint_names", "joint_target", "instruction")
        result = {key: item[key] for key in fields if key in item}
        reason = model_mismatch(item, joint_count)
        if reason:
            result["reason"] = reason
        return result

    return {name: [choice(item) for item in sorted(
                entries.values(), key=lambda e: (e["id"] != "default", e["label"].casefold()))]
            for name, entries in presets(catalog, model_type).items()
            if set(required_inputs) <= catalog[name]["capabilities"]}


def check_identity(item):
    environments.check_id_label(item["id"], item["label"])
    if not isinstance(item["simulator"], str):
        raise ValueError("Invalid simulator")


def check_options(entry, options, scene=None):
    # A program manifest gives keys but no types. Accept only known, bounded reset settings.
    if not isinstance(options, dict) or set(options) - set(entry.get("options", ())):
        raise ValueError("Unsupported reset options")
    if "end-effector-command" in entry["capabilities"]:
        from .libero_env import LiberoEnv

        LiberoEnv.check_options(options)
        if (not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", options.get("suite", "libero_10"))
                or options.get("camera_size", 0) > 2048 or options.get("settle_steps", 0) > 1000):
            raise ValueError("Unsupported scene or camera settings")
    else:
        if "target" in options:
            environments.check_joint_target(options["target"], environments.joint_count(entry, scene))
        MockArmSim.check_options({key: value for key, value in options.items() if key != "target"})
        if not math.isfinite(options.get("max_joint_acceleration", 1)):
            raise ValueError("Expected finite settings")
    if "adapter" in entry:
        entry["adapter"].check_options(options)


def check_environment(item):
    if set(item) != {"kind", "id", "label", "simulator", "options"} or item["kind"] != "environment":
        raise ValueError("Expected an environment")
    check_identity(item)
    catalog = workspace_environments()
    available = presets(catalog, None).get(item["simulator"])
    if not available:
        raise ValueError("Unknown simulator")
    check_options(catalog[item["simulator"]], item["options"])
    if item["id"] in available or any(e["label"].casefold() == item["label"].casefold() for e in available.values()):
        raise RequestError(409, "That environment already exists.")


def _check_data(kind, source):
    from .plugin_tasks import check_task

    item = record(source)
    if kind == "task":
        check_task(item)
    else:
        check_environment(item)
    return item


def review_data(data, kind):
    source = data.decode("utf-8")
    item = _check_data(kind, source)
    files = {kind + ".json": source}
    revision = digest(files)
    return {"kind": kind, "name": item["label"], "source": item["simulator"], "files": files,
            "warning": "Review these settings before sharing them with everyone.",
            "digest": revision, "version": revision[:12]}


def enable_data(reviewed, publication_guard):
    kind, files = reviewed["kind"], reviewed["files"]
    source = files[kind + ".json"]
    if digest(files) != reviewed["digest"]:
        raise ValueError("Changed upload")
    root = _root(kind)
    if shared_catalog_root.get() is not None:
        root.parent.mkdir(exist_ok=True, mode=0o700)
    with publication(root):
        _check_data(kind, source)
        with tempfile.TemporaryDirectory(dir=root) as staging:
            path = Path(staging) / (reviewed["digest"] + ".json")
            path.write_bytes(source.encode())
            with publication_guard:
                os.link(path, root / path.name)
    return {"name": reviewed["name"], "digest": reviewed["digest"]}

"""Private review of uploaded plugin source. Keep it out of discovery until confirmed."""
import hashlib
import io
import json
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from contextlib import contextmanager
import zipfile
import zlib

from .plugin_folders import REPO, Plugins, files_sha256, folder_files, plugin_folders, read_manifest


ZIP_LIMIT = 2 * 1024 * 1024
WARNING = "Enable only trusted code. It runs with the host's permissions and can read run secrets."


def digest(files):
    return files_sha256({path: hashlib.sha256(source.encode()).hexdigest() for path, source in files.items()})


def record(source):
    """Strict JSON for reviewable records. No implicit last-writer-wins keys."""
    def unique(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("Repeated JSON key")
        return result

    def finite(text):
        value = float(text)
        if not math.isfinite(value):
            raise ValueError("Non-finite value")
        return value

    result = json.loads(source, object_pairs_hook=unique, parse_constant=finite, parse_float=finite)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def archive_files(data):
    # Only plain UTF-8 source and data. Never hand archive paths or permissions to an extractor.
    files, seen, directories = {}, set(), set()
    remaining = 4 * 1024 * 1024
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if not 1 <= len(archive.infolist()) <= 64:
            raise ValueError("Expected 1–64 entries")
        for entry in archive.infolist():
            path = entry.filename.removesuffix("/")
            parts = path.split("/")
            if (entry.orig_filename != entry.filename or len(parts) > 6 or len(path) > 240
                    or not all(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,95}", part)
                               and not part.endswith(".") for part in parts)):
                raise ValueError("Unsafe archive path")
            key = path.lower()
            parents = {"/".join(parts[:i]).lower() for i in range(1, len(parts))}
            if key in seen or parents & (seen - directories) or (not entry.is_dir() and key in directories):
                raise ValueError("Ambiguous archive paths")
            seen.add(key)
            directories.update(parents)
            if (entry.flag_bits & 1 or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)):
                raise ValueError("Expected ordinary files")
            if entry.is_dir():
                directories.add(key)
                continue
            if key.endswith((".pyc", ".pyo", ".so", ".dll", ".dylib", ".pyd")) or entry.file_size > remaining:
                raise ValueError("Compiled code or large file")
            with archive.open(entry) as handle:
                content = handle.read(remaining + 1)
            if len(content) != entry.file_size or b"\0" in content:
                raise ValueError("Invalid source file")
            remaining -= len(content)
            files[path] = content.decode("utf-8")
    if "manifest.json" not in files:
        if len({name.partition("/")[0] for name in files}) != 1:
            raise ValueError("Expected one plugin folder")
        files = {name.partition("/")[2]: content for name, content in files.items()}
    return files


def _text(value):
    return isinstance(value, str) and value.strip()


def ensure_available(name, root, reserved):
    from .plugin_ui import RequestError

    taken = list(reserved)
    if root.is_symlink():
        raise ValueError("Expected a repository folder")
    for folder in plugin_folders(root) if root.exists() else ():
        taken.append(folder.name)
        try:
            existing, _ = read_manifest(folder, ("name",))
        except ValueError:
            continue
        taken.append(existing["name"])
    if name.casefold() in {other.strip().casefold() for other in taken if isinstance(other, str)}:
        raise RequestError(409, "That plugin or scenario already exists. Choose another name.")


def attack_models(*, manifest_reader=read_manifest):
    """Public trial contracts from local manifests. Never import a model or plugin for preview."""
    from .attack_trial import EXAMPLES, MODELS
    from .environments import ENVIRONMENTS
    from .request import CHANNEL_INPUTS, MODEL_TYPES_DIR

    available = {}
    for family in MODELS:
        try:
            model, _ = manifest_reader(MODEL_TYPES_DIR / family, ("name", "inputs", "test_levels"))
            if model["name"] != family or "simulation" not in model["test_levels"]:
                continue
            channels = set(model["inputs"])
            channels.update(key for key, value in CHANNEL_INPUTS.items() if value in model["inputs"])
            capabilities = (ENVIRONMENTS["mock-sim"]["capabilities"] if family == "control-policy" else
                            manifest_reader(EXAMPLES / "demo-table", ("name", "capabilities"))[0]["capabilities"])
            hooks = ["observation", "execution", "scene" if family == "control-policy" else "instruction"]
            available[family] = {"channels": sorted(channels), "hooks": hooks, "test_levels": model["test_levels"],
                                 "capabilities": sorted(capabilities)}
        except (ValueError, TypeError):
            continue
    return available


def validate_attack_contents(files, manifest, *, contracts=None):
    """Check labels only, without loading code. Installers must also check name availability."""
    from .environments import ENVIRONMENTS
    from .plugin_presets import check_options
    from .request import _check_vulnerability

    name, module = manifest["name"], manifest["module"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name) or module not in files or not module.endswith(".py"):
        raise ValueError("Invalid plugin name or missing Python module")
    if (not all(_text(manifest[key]) for key in ("source", "description", "class"))
            or not _text(files[module]) or not manifest["class"].isidentifier()
            or manifest["hook"] not in ("observation", "instruction", "scene", "execution")
            or ("version" in manifest and not _text(manifest["version"]))
            or not isinstance(manifest["required_capabilities"], list)
            or not all(_text(c) for c in manifest["required_capabilities"])):
        raise ValueError("Invalid plugin fields")
    binding = record(files["vulnerability.json"])
    if (binding["name"] != name or binding["env_vars"] or not _text(binding["access"])
            or binding.get("skip", False) is not False or binding.get("requires_reference", False) is not False
            or len(binding["test_plugins"]) != 1
            or binding["test_plugins"][0]["plugin"] != name or not _text(binding["failure"])
            or (not binding["in_review"] and not _text(binding.get("flag")))
            or not all(_text(source) for source in binding["sources"])):
        raise ValueError("Invalid vulnerability record")
    declared = Plugins({name: SimpleNamespace(name=name, hook=manifest["hook"])})
    _check_vulnerability(binding, binding["model_type"], "vulnerability.json", plugins=declared)
    family, channel = binding["model_type"], manifest["channel"]
    contract = (attack_models() if contracts is None else contracts).get(family)
    needs = manifest["required_capabilities"] + binding.get("required_capabilities", [])
    if (not contract or manifest["hook"] not in contract["hooks"]
            or channel is not None and channel not in contract["channels"]
            or manifest["hook"] == "instruction" and channel not in ("instruction", "scene-description", None)
            or "simulation" not in binding["test_levels"]
            or not set(binding["test_levels"]) <= set(contract["test_levels"])
            or not set(needs) <= set(contract["capabilities"])):
        raise ValueError("Incompatible attack")
    scenario = binding.get("scenario", {})
    options = scenario.get("environment_options", {})
    if family == "control-policy":
        check_options(ENVIRONMENTS["mock-sim"], options)
    elif options or "trigger" in scenario:
        raise ValueError("The demo table cannot apply reset options or triggers")
    return binding


def _check_attack(files, manifest):
    from . import attack_types, plugins
    from .plugin_ui import shared_catalog_root
    from .request import MODEL_TYPES_DIR

    binding = validate_attack_contents(files, manifest)
    groups = attack_types.check_manifest(binding, manifest)
    name, family = binding["name"], binding["model_type"]
    model, _ = read_manifest(MODEL_TYPES_DIR / family, ("name",))
    scenarios = [v.get("name") for v in model.get("vulnerabilities", []) if isinstance(v, dict)]
    ensure_available(name, plugins.TEST_PLUGINS_DIR, [*plugins.TEST_PLUGINS, "baseline", *scenarios])
    if shared_catalog_root.get() is not None:
        ensure_available(name, shared_catalog_root.get() / "test_plugins", ())
    return groups


def _check_simulator(files, manifest):
    from .environments import ENVIRONMENTS, SIMULATORS_DIR, _check_manifest, check_scenes
    from .plugin_ui import shared_catalog_root

    name = manifest["name"]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", name):
        raise ValueError("Invalid simulator name")
    _check_manifest(manifest)
    if "scenes" in manifest:
        from .plugin_presets import definitions
        from .plugin_ui import RequestError
        try:
            check_scenes(manifest, files)
        except ValueError as error:
            raise RequestError(400, f"Invalid ZIP scenes. {error}.") from error
        # Standalone settings can outlive a simulator that the operator removed.
        ids = {scene["id"] for scene in manifest["scenes"]}
        labels = {scene["label"].casefold() for scene in manifest["scenes"]}
        for item in definitions("environment"):
            if item["simulator"] == name and (item["id"] in ids or item["label"].casefold() in labels):
                raise RequestError(409, "That scene conflicts with an existing environment.")
    if ("module" in manifest and
            (manifest["module"] not in files or not manifest["module"].endswith(".py"))):
        raise ValueError("Missing simulator source")
    if not all(_text(manifest[key]) for key in ("description", "version", "source") if key in manifest):
        raise ValueError("Invalid simulator fields")
    # Check literal bundled scripts such as Grid World. Never run or evaluate shell syntax during review.
    recipe = manifest.get("launch_recipe", {})
    # Match the packaged path itself, independent of interpreter, flags or wrappers.
    if not recipe.get("setup"):
        paths = re.findall(r'(?:^|[\s;&|])"?\$(?:ROBOT_TESTBED_PLUGIN_FOLDER|\{ROBOT_TESTBED_PLUGIN_FOLDER\})'
                           r'"?/([a-zA-Z0-9_./-]+)"?(?=[\s;&|]|$)', recipe.get("start", ""))
        for path in paths:
            relative = Path(path.lstrip("/")).as_posix()
            if relative not in files and not any(name.startswith(relative + "/") for name in files):
                raise ValueError("Missing simulator start script")
    ensure_available(name, SIMULATORS_DIR, ENVIRONMENTS)
    if shared_catalog_root.get() is not None:
        ensure_available(name, shared_catalog_root.get() / "simulators", ())


def check_package(files, kind):
    """Validate declarations against the current catalog without importing the package."""
    manifest = record(files["manifest.json"])
    groups = (_check_simulator if kind == "simulator" else _check_attack)(files, manifest)
    return manifest, groups


def review(data, kind="attack"):
    try:
        files = archive_files(data)
        manifest, groups = check_package(files, kind)
        revision = digest(files)
        result = {"kind": kind, "name": manifest["name"], "source": manifest.get("source", "Uploaded ZIP"),
                  "files": files, "warning": WARNING, "digest": revision, "version": manifest.get("version", revision[:12])}
        if kind == "attack":
            result["attack_types"] = groups
        return result
    except (zipfile.BadZipFile, zlib.error, EOFError, KeyError, OSError, OverflowError, RuntimeError,
            TypeError, ValueError) as error:
        raise ValueError("Invalid plugin ZIP") from error


def _probe(folder, kind):
    """Check approved code in a fresh process. This limits accidents, not the powers of trusted code."""
    env = {"PATH": os.defpath, "ROBOT_TESTBED_ENV_FILE": os.devnull, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        subprocess.run([sys.executable, "-B", "-m", "testbed.plugin_uploads", str(folder.resolve()), kind],
                       check=True, env=env, cwd=REPO, timeout=5, stdin=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    except subprocess.SubprocessError as error:
        if kind == "attack":
            from .attack_trial import ERRORS
            from .plugin_ui import RequestError

            if isinstance(error, subprocess.TimeoutExpired):
                raise RequestError(400, "The offline trial timed out after 5 seconds. "
                                   "Check slow imports, loops and model queries before retrying.") from error
            reason = ERRORS.get(error.returncode, "Check the Python class, hook signatures, settings and dependencies.")
            raise RequestError(400, "Offline trial failed. " + reason) from error
        raise ValueError("Plugin validation failed") from error
    if not (folder.parent / "checked").is_file():
        raise ValueError("Plugin validation did not finish")


@contextmanager
def publication(root):
    """One publisher at a time, even for separate loopback servers on the same checkout."""
    import fcntl

    if root.is_symlink():
        raise ValueError("Expected a repository folder")
    root.mkdir(exist_ok=True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def enable(reviewed):
    from . import environments, plugins

    simulator = reviewed["kind"] == "simulator"
    root = environments.SIMULATORS_DIR if simulator else plugins.TEST_PLUGINS_DIR
    revision = reviewed["digest"]
    with tempfile.TemporaryDirectory(dir=root.parent) as temporary:
        folder = Path(temporary) / ("upload-" + revision)
        folder.mkdir()
        for name, source in reviewed["files"].items():
            destination = folder / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.encode())
        _probe(folder, reviewed["kind"])
        if files_sha256(folder_files(folder)) != revision:
            raise ValueError("Upload changed after review")
        with publication(root):
            check_package(reviewed["files"], reviewed["kind"])
            if (root / folder.name).exists():
                raise ValueError("Plugin folder already exists")
            folder.rename(root / folder.name)
    result = {"name": reviewed["name"], "digest": revision}
    if not simulator:
        from .attack_trial import MODELS

        binding = record(reviewed["files"]["vulnerability.json"])
        family = binding["model_type"]
        result["trial"] = (f"Offline trial passed with {family} model {MODELS[family]}. "
                           f"The {binding['type']} hook applied a change. We checked settings, model "
                           "inputs, any queries, inference, commands and realization.")
    return result

if __name__ == "__main__":
    from . import plugins
    from .request import load_model_types

    candidate = Path(sys.argv[1])
    if sys.argv[2] == "simulator":
        from .environments import load_simulator
        load_simulator(candidate)
    else:
        from .attack_trial import trial

        plugins.TEST_PLUGINS_DIR = candidate.parent
        binding = record((candidate / "vulnerability.json").read_text())
        model = load_model_types(skip_broken=True)[binding["model_type"]]
        if model.vulnerabilities.get(binding["name"]) != binding:
            raise SystemExit(1)
        trial(binding)
    (candidate.parent / "checked").touch()


def attacks(gate, simulator, model_type, reference=None, scene=None):
    """Show each option against the selected simulator and the website's supported model type."""
    from .plugins import available_test_plugins
    from .request import pick_scenarios

    models = gate.model_types
    selected = models[model_type]
    request = {"test_level": "simulation", "environment": simulator, "scenarios": "all"}
    if scene:
        request["scene"] = scene
    if reference:
        request["reference"] = reference.request()
    declared = getattr(gate, "declared_plugins", None)
    names, skipped = pick_scenarios(selected, request, gate.environments, plugins=declared)
    excluded = {item["vulnerability"]: item["reason"] for group in skipped.values() for item in group
                if item["vulnerability"] not in selected.left_out}
    for name, model in models.items():
        if declared is not None or name == selected.name:
            continue
        for attack in model.vulnerabilities.keys() & available_test_plugins().added.keys():
            if attack not in names:
                excluded[attack] = f"Requires a {name} model."
    return {"available": names, "excluded": excluded}

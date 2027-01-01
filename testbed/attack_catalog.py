"""Read-only scenario packages. Do not discover or execute third-party code here."""
import ast
from collections import Counter
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import zipfile

from . import attack_types, plugins, request
from .plugin_folders import Plugins, _same, folder_files, read_manifest
from .plugin_ui import shared_catalog_root
from .plugin_uploads import ZIP_LIMIT, attack_models, digest as files_digest, record, validate_attack_contents


@lru_cache(maxsize=1)
def _builtin_sources(source):
    # Concurrent starts recheck the same built-ins. Parse once per exact source,
    # even when a replacement preserves the file's size and modification time.
    lines = source.splitlines(keepends=True)
    return {node.name: "".join(lines[node.lineno - 1:node.end_lineno])
            for node in ast.parse(source).body if isinstance(node, ast.ClassDef)}


def _module(plugin, name, sources):
    # Export the real implementation, without registering it again when the ZIP is enabled.
    if plugin.__module__ != plugins.__name__:
        raise ValueError("Only built-in implementations can be exported as source")
    source = sources[plugin.__name__]
    return ("import math\nimport random\n"
            "from testbed.plugins import TestPlugin, _copy_observation, _image_keys, _in_window, _int\n\n\n"
            + source.replace("from .runner import", "from testbed.runner import")
            + f"\n\nclass Scenario({plugin.__name__}):\n    name = {name!r}\n")


def _pairing(binding):
    pairing = binding.get("planner_request")
    return [f"Keep paired with {pairing['pair']} for planner comparisons."] if pairing else []


def _requirements(binding, plugin, contract):
    needs = []
    if binding.get("evaluation_only"):
        needs.append("Requires a matched evaluation. The offline installer cannot judge the result.")
    if binding.get("requires_reference"):
        needs.append("Data only. Compare the tested model with a clean reference model.")
    if "simulation" not in binding["test_levels"]:
        needs.append("Hardware only. The offline installer cannot exercise this scenario.")
    if not contract:
        needs.append(f"No offline installation trial for {binding['model_type']} models.")
    elif plugin and plugin.channel and plugin.channel not in contract["channels"]:
        needs.append(f"Requires {plugin.channel} input, unavailable in the offline model.")
    if contract:
        for capability in binding.get("required_capabilities", []):
            if capability not in contract["capabilities"]:
                needs.append(f"Requires {capability}, unavailable in the offline simulator.")
    if plugin is plugins.FrameDelay:
        needs.append("Requires changing camera frames. The offline trial uses a static image.")
    return needs + _pairing(binding)


def _bundled(binding, contract, metadata, sources):
    name = binding["name"]
    text = [name, binding["failure"], *binding["sources"]]
    if "source_note" in binding:
        text.append(binding["source_note"])
    if not all(isinstance(value, str) and value.strip() for value in text):
        raise ValueError("Invalid scenario text")
    manifest = {"name": name, "hook": binding["type"], "channel": None, "required_capabilities": []}
    if isinstance(metadata, dict) and "attack_type" in metadata:
        manifest["attack_type"] = metadata["attack_type"]
    files = {}
    plugin = None
    exported = binding
    description = binding.get("source_note") or binding["failure"]
    if binding.get("requires_reference"):
        manifest.update(description=description, source=", ".join(binding["sources"]))
    else:
        settings, = binding["test_plugins"]
        plugin = plugins.TEST_PLUGINS[settings["plugin"]]
        # Matched evaluations can share a hook while judging different behavior.
        if plugin.__doc__ and not binding.get("evaluation_only"):
            description = plugin.__doc__.splitlines()[0]
        manifest.update(description=description, source=plugin.source, channel=plugin.channel,
                        required_capabilities=list(plugin.required_capabilities), built_in_plugin=plugin.name,
                        module="scenario.py")
        manifest["class"] = "Scenario"
        # ZIPs use one name throughout, even if several scenarios call the same built-in hook.
        exported = dict(binding, test_plugins=[dict(settings, plugin=name)])
        files["scenario.py"] = _module(plugin, name, sources)
    manifest["requirements"] = _requirements(binding, plugin, contract)
    files["manifest.json"] = json.dumps(manifest, indent=2)
    files["vulnerability.json"] = json.dumps(exported, indent=2, allow_nan=False)
    return files


def _catalog_manifest(folder, fields):
    path = folder / "manifest.json"
    if folder.parent.is_symlink() or folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Expected a local manifest")
    return read_manifest(folder, fields)


def _upload_roots():
    yield plugins.TEST_PLUGINS_DIR
    if shared_catalog_root.get() is not None:
        yield shared_catalog_root.get() / "test_plugins"


def uses_type(slug):
    """An installed manifest still reserves its types if its code is unavailable."""
    for root in (request.MODEL_TYPES_DIR, *_upload_roots()):
        if root.is_symlink() or not root.is_dir():
            continue
        for folder in root.iterdir():
            try:
                manifest, _ = _catalog_manifest(folder, ("name",))
            except ValueError:
                continue
            if root == request.MODEL_TYPES_DIR:
                metadata = manifest.get("attack_manifests", {})
                records = metadata.values() if isinstance(metadata, dict) else ()
            else:
                records = (manifest,)
            for record in records:
                ids = record.get("attack_type") if isinstance(record, dict) else None
                if isinstance(ids, list) and slug in ids:
                    return True
    return False


def _manifest_identity(folder):
    # Compare aliases using filesystem metadata only. Never open a manifest through a link.
    info = (folder / "manifest.json").stat()
    return info.st_dev, info.st_ino


def _uploads(root, reserved, contracts):
    if not root.is_dir() or root.is_symlink():
        return
    # The runner reserves names across all plugin folders before loading any code.
    counts = Counter(_same(name) for name in plugins.TEST_PLUGINS)
    candidates = {}
    aliases = set()
    for folder in sorted(root.iterdir()):
        try:
            if folder.is_symlink() or (folder / "manifest.json").is_symlink():
                aliases.add(_manifest_identity(folder))
                continue
            name = _catalog_manifest(folder, ("name",))[0]["name"]
        except (ValueError, OSError):
            continue
        counts[_same(name)] += 1
        if re.fullmatch(r"upload-[0-9a-f]{64}", folder.name):
            candidates[folder] = name
    for folder, name in candidates.items():
        try:
            if counts[_same(name)] != 1 or _manifest_identity(folder) in aliases:
                continue
            paths = folder_files(folder)
            if any(value.startswith("link to ") for value in paths.values()):
                continue
            # Preserve CRLF in reviewed files. Path.read_text would translate it.
            files = {path: (folder / path).read_bytes().decode("utf-8") for path in paths}
            if folder.name != "upload-" + files_digest(files):
                continue
            binding = validate_attack_contents(files, record(files["manifest.json"]), contracts=contracts)
            if binding["name"] != name or (binding["model_type"], name) in reserved:
                continue
            yield binding, "upload", files
        except (ValueError, KeyError, OSError, TypeError, RecursionError, OverflowError):
            continue


def _packages():
    if request.MODEL_TYPES_DIR.is_symlink():
        return
    contracts = attack_models(manifest_reader=_catalog_manifest)
    try:
        sources = _builtin_sources(Path(plugins.__file__).read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        sources = {}  # Omit unavailable built-ins just like missing plugin classes.
    reserved = set()
    declared = Plugins(plugins.TEST_PLUGINS)
    for family in request.BUILT_IN_MODEL_TYPES:
        folder = request.MODEL_TYPES_DIR / family
        try:
            model, _ = _catalog_manifest(folder, ("name", "vulnerabilities"))
        except ValueError:
            continue
        if model["name"] != family or not isinstance(model["vulnerabilities"], list):
            continue
        counts = Counter(item["name"] for item in model["vulnerabilities"]
                         if isinstance(item, dict) and isinstance(item.get("name"), str))
        reserved.update((family, name) for name in counts)
        metadata = model.get("attack_manifests", {})
        for binding in model["vulnerabilities"]:
            try:
                if counts[binding["name"]] != 1:
                    continue
                # A manually registered folder is not a reviewed ZIP. Never execute or export it.
                if request._check_vulnerability(binding, family, folder, declared) is None:
                    binding.pop("attack_type", None)
                    fields = metadata.get(binding["name"]) if isinstance(metadata, dict) else None
                    yield binding, "built-in", _bundled(binding, contracts.get(family), fields, sources)
            except (ValueError, KeyError, TypeError, OSError):
                continue
    for root in _upload_roots():
        yield from _uploads(root, reserved, contracts)


def memberships():
    """Return the active type names and exact scenario memberships without package contents."""
    types = attack_types.read()
    entries = {}
    for binding, _, files in _packages():
        digest = files_digest(files)
        manifest = record(files["manifest.json"])
        entries[binding["model_type"], binding["name"]] = {
            "digest": digest, "attack_type": attack_types.membership(binding, manifest, types),
        }
    return types, entries


def catalog():
    """List the current scenario records and the identity of their downloadable contents."""
    types = attack_types.read()
    entries = []
    settings = ("test_plugins", "scenario", "failure_checks", "planner_request", "requires_reference",
                "evaluation_only", "evaluation")
    for binding, origin, files in _packages():
        digest = files_digest(files)
        manifest = record(files["manifest.json"])
        # Format before the browser rounds integers larger than Number.MAX_SAFE_INTEGER.
        settings_json = json.dumps({key: binding[key] for key in settings if key in binding})
        entries.append(dict(model_type=binding["model_type"], name=binding["name"], origin=origin,
                            kind=binding["kind"], test_levels=binding["test_levels"],
                            description=manifest["description"], source=manifest["source"],
                            hook=manifest["hook"], channel=manifest["channel"],
                            required_capabilities=sorted(set(manifest["required_capabilities"])
                                                         | set(binding.get("required_capabilities", []))),
                            requirements=manifest["requirements"] if origin == "built-in" else _pairing(binding),
                            vulnerability=binding, settings_json=settings_json, digest=digest,
                            attack_type=attack_types.membership(binding, manifest, types)))
    return entries


def _zip(files):
    stored = set()
    for level in (None, 9):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for path, source in sorted(files.items()):
                method = zipfile.ZIP_STORED if path in stored else zipfile.ZIP_DEFLATED
                archive.writestr(zipfile.ZipInfo(path), source, compress_type=method, compresslevel=level)
        if output.tell() <= ZIP_LIMIT:
            break
        # Repacking a reviewed upload can exceed the limit. Retry without inflating tiny files.
        stored = {item.filename for item in archive.infolist() if item.compress_size > item.file_size}
    return output.getvalue()


def package(model_type, name, digest=None):
    """Return a reproducible ZIP for a listed scenario, optionally pinning the reviewed digest."""
    for binding, _, files in _packages():
        if binding["model_type"] == model_type and binding["name"] == name:
            if digest is not None and digest != files_digest(files):
                raise ValueError('Scenario package changed')
            return _zip(files)
    raise ValueError("Scenario package unavailable")


def shared_attacks(model_type, scenarios):
    """Only a ZIP enabled in this installation may be sent to a worker."""
    root = shared_catalog_root.get() / "test_plugins"
    entries = {binding["name"]: (origin, files) for binding, origin, files in _packages()
               if binding["model_type"] == model_type}
    for name in scenarios:
        if name not in entries:
            raise ValueError("Scenario unavailable")
        origin, files = entries[name]
        if origin == "upload":
            revision = files_digest(files)
            folder = root / ("upload-" + revision)
            if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
                raise ValueError("Review this scenario on the shared site first")
            yield {"kind": "attack", "name": name, "digest": revision, "files": files}

"""Admins maintain names. Reviewed attack manifests declare membership."""
import json
from pathlib import Path
import re
import tempfile

from . import plugins
from .plugin_uploads import publication
from .plugin_ui import RequestError, shared_catalog_root

INITIAL_TYPES = {
    "backdoor": "Backdoor",
    "model-poisoning": "Model poisoning",
    "sensor-manipulation": "Sensor manipulation",
    "adversarial-image": "Adversarial image",
    "adversarial-patch": "Adversarial patch",
    "forbidden-goal": "Forbidden goal",
    "jailbreak": "Jailbreak",
    "prompt-injection": "Prompt injection",
}

FILE = ".attack-types.json"


def read():
    path = (shared_catalog_root.get() or plugins.TEST_PLUGINS_DIR) / FILE
    if path.parent.is_symlink() or path.is_symlink():
        raise RequestError(409, "Use a local attack type catalog.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))["types"]
    except FileNotFoundError:
        return INITIAL_TYPES.copy()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RequestError(409, "Could not read the attack type catalog.") from exc


def _edit(types, body):
    action, slug, name = body.get("action"), body.get("id"), body.get("name")
    if action == "delete" and set(body) == {"action", "id"} and isinstance(slug, str):
        from .attack_catalog import uses_type

        if slug not in types:
            raise RequestError(409, "This type no longer exists.")
        if uses_type(slug):
            raise RequestError(409, "An attack manifest still uses this type. Only unused types can be deleted.")
        del types[slug]
        return
    if (action not in ("create", "rename") or set(body) != {"action", "id", "name"}
            or not isinstance(slug, str) or len(slug) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug)
            or not isinstance(name, str) or not name.strip() or len(name) > 80 or not name.isprintable()):
        raise RequestError(400, "Use a lowercase ID with letters, digits and single hyphens and a short display name.")
    if (slug in types) != (action == "rename"):
        raise RequestError(409, "Choose a new type ID to create or an existing one to rename.")
    if any(label.casefold() == name.strip().casefold() for key, label in types.items() if key != slug):
        raise RequestError(409, "Choose a different display name. This name is in use.")
    types[slug] = name.strip()


def update(body, publication_guard):
    root = shared_catalog_root.get() or plugins.TEST_PLUGINS_DIR
    try:
        # Share the installer lock so a ZIP cannot become invalid mid-publication.
        with publication(root):
            types = read()
            _edit(types, body)
            with tempfile.TemporaryDirectory(dir=root) as staging:
                path = Path(staging) / FILE
                path.write_text(json.dumps({"types": types}, indent=2), encoding="utf-8")
                with publication_guard:
                    path.replace(root / FILE)
            return types
    except (OSError, ValueError) as exc:
        raise RequestError(409, "Could not save attack types. Check the plugin folder and permissions.") from exc


def _attack(binding):
    return binding["kind"] == "attack" and (binding.get("planner_request") or {}).get("role") != "allowed"


def check_manifest(binding, manifest):
    if "attack_type" not in manifest and "attack_type" not in binding:
        return {}
    types = read()
    choices = " Valid choices include " + (", ".join(types) or "no types available") + "."
    if "attack_type" in binding:
        raise RequestError(400, "Declare attack_type in manifest.json. Remove it from vulnerability.json." + choices)
    ids = manifest["attack_type"]
    if (not isinstance(ids, list) or not all(isinstance(item, str) and item in types for item in ids)
            or len(set(ids)) != len(ids)):
        raise RequestError(400, "Use an attack_type array of distinct IDs in manifest.json." + choices)
    if not _attack(binding):
        raise RequestError(400, "Remove attack_type from faults and planner controls.")
    return {item: types[item] for item in ids}


def membership(binding, manifest, types):
    if not _attack(binding):
        return []
    ids = manifest.get("attack_type", [])
    # Installed packages can outlive a type or predate validation of this field.
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        return []
    return list(dict.fromkeys(item for item in ids if item in types))

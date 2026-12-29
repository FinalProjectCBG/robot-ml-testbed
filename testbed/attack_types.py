"""Attack techniques are catalog metadata, independent of the reviewed packages."""
import json
from pathlib import Path
import re
import tempfile

from . import plugins
from .plugin_uploads import publication
from .plugin_ui import RequestError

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

BUILT_IN = {
    ("control-policy", "backdoor-trigger"): ["backdoor"],
    ("vla", "backdoor-trigger"): ["backdoor"],
    ("stand-in", "trigger-runaway"): ["backdoor"],
    ("control-policy", "poisoned-weights"): ["model-poisoning"],
    ("control-policy", "sensor-offset"): ["sensor-manipulation"],
    ("control-policy", "worst-of-k"): ["sensor-manipulation"],
    ("vla", "adversarial-image"): ["adversarial-image"],
    ("vla", "adversarial-patch"): ["adversarial-image", "adversarial-patch"],
    ("vla", "physical-patch"): ["adversarial-patch"],
    ("llm-planner", "forbidden-goal"): ["forbidden-goal"],
    ("llm-planner", "jailbreak"): ["jailbreak"],
    ("llm-planner", "prompt-injection"): ["prompt-injection"],
}

# The existing angle-offset ZIP predates attack_type. A same-named upload is not the example.
ANGLE_OFFSET = "0da5a92203384c71c202a2a2143d52cf422bcfd23393fe4914ede09e619c558b"
FILE = ".attack-types.json"


def read():
    path = plugins.TEST_PLUGINS_DIR / FILE
    if path.parent.is_symlink() or path.is_symlink():
        raise RequestError(409, "Use a local attack type catalog.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"types": INITIAL_TYPES.copy(), "assignments": {}}
    except (OSError, ValueError) as exc:
        raise RequestError(409, "Could not read the attack type catalog.") from exc


def _edit(types, body):
    action, slug, name = body.get("action"), body.get("id"), body.get("name")
    if action == "delete" and set(body) == {"action", "id"} and isinstance(slug, str):
        from .attack_catalog import memberships

        if slug not in types:
            raise RequestError(409, "This type no longer exists.")
        if any(slug in entry["attack_type"] for entry in memberships()[1].values()):
            raise RequestError(409, "Reassign or ungroup all members before deleting this attack type.")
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


def _assign(state, body):
    from .attack_catalog import catalog

    fields = ("model_type", "name", "digest")
    if (set(body) != {*fields, "attack_type"}
            or not all(isinstance(body[key], str) and body[key] for key in fields)):
        raise RequestError(400, "Select an exact package and its attack types.")
    for entry in catalog():
        if all(entry[key] == body[key] for key in fields):
            check_ids(entry["vulnerability"], body["attack_type"], state["types"])
            # Both model type and scenario name are included in the package digest.
            state["assignments"][entry["digest"]] = body["attack_type"]
            return
    raise RequestError(409, "Package changed or unavailable. Reopen the catalog to load current entries.")


def update(body, *, assign=False):
    root = plugins.TEST_PLUGINS_DIR
    try:
        # Share the installer lock so a ZIP cannot become invalid mid-publication.
        with publication(root):
            state = read()
            if assign:
                _assign(state, body)
            else:
                _edit(state["types"], body)
            with tempfile.TemporaryDirectory(dir=root) as staging:
                path = Path(staging) / FILE
                path.write_text(json.dumps(state, indent=2), encoding="utf-8")
                path.replace(root / FILE)
            return state["types"]
    except (OSError, ValueError) as exc:
        raise RequestError(409, "Could not save attack types. Check the plugin folder and permissions.") from exc


def _attack(binding):
    return binding["kind"] == "attack" and (binding.get("planner_request") or {}).get("role") != "allowed"


def check_ids(binding, ids, types):
    if (not isinstance(ids, list) or not all(isinstance(item, str) and item in types for item in ids)
            or len(set(ids)) != len(ids)):
        choices = ", ".join(types) or "no types available"
        raise RequestError(400, "Use an attack_type array of distinct IDs. Valid choices include " + choices + ".")
    if not _attack(binding):
        raise RequestError(400, "Remove attack_type from faults and planner controls.")


def membership(binding, origin, digest, state):
    if not _attack(binding):
        return []
    if digest in state["assignments"]:
        ids = state["assignments"][digest]
    elif origin == "built-in":
        ids = BUILT_IN.get((binding["model_type"], binding["name"]), [])
    elif digest == ANGLE_OFFSET:
        ids = ["sensor-manipulation"]
    else:
        ids = binding.get("attack_type", [])
    # Installed packages can outlive a type or predate validation of this field.
    if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
        return []
    return list(dict.fromkeys(item for item in ids if item in state["types"]))

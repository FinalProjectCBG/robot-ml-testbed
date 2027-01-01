"""Resolve Workspace scenario selectors against one model and its compatible scenarios."""
import hashlib
import json

from .attack_catalog import memberships
from .plugin_ui import RequestError


SCOPES = {"all": None, "all scenarios": None, "all attacks": "attack", "all faults": "fault"}


def normalize_scope(selection):
    if selection.get("attacks") == "all scenarios":
        selection["attacks"] = "all"


def _match(family, name, types, entries):
    binding = family.vulnerabilities[name]
    entry = entries.get((family.name, name))
    if entry:
        digest = entry["digest"]
        groups = {slug: types[slug] for slug in entry["attack_type"]}
    else:
        # A locally registered binding can run without a downloadable package.
        # The run also pins its plugin files separately.
        digest = hashlib.sha256(json.dumps(binding, sort_keys=True).encode()).hexdigest()
        groups = {}
    match = {"name": name, "kind": binding["kind"], "digest": digest, "attack_types": groups}
    if pair := binding.get("planner_request"):
        match["pair"] = pair["pair"]
        if pair["role"] == "allowed":
            match["kind"] = "control"
    return match


def resolve(family, names, groups, available, excluded, *, include_controls=True):
    types, entries = memberships()
    records = {name: _match(family, name, types, entries) for name in family.vulnerabilities}
    for name in available:
        item = records[name]
        if include_controls and item["kind"] != "control" and "pair" in item and item["pair"] not in available:
            excluded[name] = f"Paired control {item['pair']} is unavailable."
    available = [name for name in available if records[name]["kind"] != "control" and name not in excluded]
    alternatives = (" Try " + ", ".join(available[:3]) + "." if available
                    else " Choose another simulator, task or model.")
    for slug in groups:
        if slug not in types:
            raise RequestError(400, f"Unknown attack type {slug}. Refresh the choices." + alternatives)
    if isinstance(names, str):
        kind = SCOPES[names]
        selected = [name for name in available if not kind or records[name]["kind"] == kind]
        omitted = {name: reason for name, reason in excluded.items()
                   if not kind or records.get(name, {}).get("kind") == kind}
    else:
        grouped = [name for name, item in records.items() if item["attack_types"].keys() & set(groups)]
        selected, omitted = [], {}
        for name in dict.fromkeys([*names, *grouped]):
            if name in available:
                selected.append(name)
            elif name in excluded:
                omitted[name] = excluded[name]
            elif name in records and records[name]["kind"] == "control":
                raise RequestError(400, f"Choose {records[name]['pair']} to include its planner control.")
            else:
                families = sorted(other for other, member in entries if member == name and other != family.name)
                if not families:
                    raise RequestError(400, "Choose a known attack or fault." + alternatives)
                omitted[name] = "Requires a " + " or ".join(families) + " model."
        for slug in groups:
            if not any(slug in item["attack_types"] for item in records.values()):
                omitted["group:" + slug] = f"{types[slug]} has no members for {family.name}."
    matches, assumptions = [], []
    for name in selected:
        matches.append(records[name])
        if include_controls and (pair := records[name].get("pair")):
            matches.append(records[pair])
            assumptions.append(f"Included {pair} as the harmless planner control for {name}.")
    return {"available": [item["name"] for item in matches], "excluded": omitted,
            "assumptions": assumptions,
            "no_match": "No matching scenarios. " + " ".join(omitted.values()) + alternatives if not matches else None,
            "selectors": {"attacks": names, "attack_types": groups},
            "attack_types": {slug: types[slug] for slug in groups},
            "matches": matches,
            "counts": {kind + "s": sum(item["kind"] == kind for item in matches)
                       for kind in ("attack", "fault", "control")}}

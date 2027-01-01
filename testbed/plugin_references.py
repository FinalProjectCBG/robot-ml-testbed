"""Operator-verified reference pairings for Workspace. Only names cross the input boundary."""
import hashlib
import re
import sys
from dataclasses import dataclass

from .adapters import content_sha256
from .plugin_models import MAX_MODEL_BYTES, policy_inputs
from .plugin_ui import RequestError


@dataclass(frozen=True)
class Reference:
    for_sha256: str
    summary: dict
    model: dict
    target: dict = None

    def request(self):
        return {"model": self.model, "tolerance": self.summary["tolerance"]}


def registrations(items, models):
    if not isinstance(items, list):
        raise ValueError("Expected a references list.")
    local_vlas = {m["name"]: m["model"] for m in models if m["model_type"] == "vla" and "machine" not in m["model"]}
    references, seen = [], set()
    for item in items:
        fields = {"for_sha256", "name", "sha256", "tolerance"}
        if not isinstance(item, dict) or set(item) not in (fields | {"path"}, fields | {"for_model"}):
            raise ValueError("Supply a verified pairing, name, path and tolerance.")
        name, target, sha, tolerance = (item[key] for key in ("name", "for_sha256", "sha256", "tolerance"))
        if (not isinstance(name, str) or not name.strip() or name != name.strip() or not name.isprintable()
                or len(name) > 96
                or not all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in (target, sha))
                or type(tolerance) not in (float, int) or not 0 <= tolerance <= sys.float_info.max
                or target == sha):
            raise ValueError("Check each reference name, SHA-256 and tolerance.")
        tested = item.get("for_model")
        if "for_model" in item:
            if not isinstance(tested, str) or tested not in local_vlas or name not in local_vlas or tested == name:
                raise ValueError("Pair two distinct registered local VLAs.")
            spec = dict(local_vlas[name])
            if "adapter" in spec:
                spec["sha256"] = sha
        else:
            if not isinstance(item["path"], str) or not item["path"].strip():
                raise ValueError("Supply a clean control policy file.")
            spec = {"adapter": "numpy-mlp", "source": name, "path": item["path"], "sha256": sha}
        key = (tested, target, name.casefold())
        if key in seen:
            raise ValueError("Use distinct reference names for this model.")
        seen.add(key)
        summary = {"name": name, "sha256": sha, "tolerance": tolerance}
        references.append(Reference(target, summary, spec, {"name": tested, **local_vlas[tested]} if tested else None))
    return references


def question(model, available):
    names = ", ".join(item["name"] for item in available)
    return f'Which verified reference should we use for {model["name"]}? {names}.'


@dataclass(frozen=True)
class SharedReference:
    """Only a configured data checkpoint may serve as a clean reference."""
    target: object
    summary: dict

    def request(self):
        return {}  # Metadata-only capability probe.

    def matches(self, model):
        pin = model.get("manifest")
        if isinstance(self.target, dict):
            return self.target == pin
        if pin and pin["adapter"] == "numpy-mlp":
            return pin["files"][0]["digest"] == "sha256:" + self.target
        return self.target == model.get("sha256")


def shared_references(items, metadata):
    from .model_sources import location, resolve

    def checkpoint(link):
        if not isinstance(link, str):
            raise ValueError("Choose a pinned public checkpoint.")
        _, _, kind, commit, _ = location(link)
        if kind not in ("blob", "resolve") or not re.fullmatch("[a-f0-9]{40}", commit):
            raise ValueError("Pin each reference to an immutable file link.")
        result, = resolve(link, metadata=metadata)
        return result

    if not isinstance(items, list):
        raise ValueError("Expected a reference list.")
    references = []
    for item in items:
        required = {"name", "tolerance", "link"}
        if not isinstance(item, dict) or set(item) not in (required | {"for_sha256"}, required | {"for_link"}):
            raise ValueError("Supply a reviewed reference pairing.")
        name, tolerance = item["name"], item["tolerance"]
        if (not isinstance(name, str) or not name.strip() or name != name.strip()
                or not name.isprintable() or len(name) > 96
                or type(tolerance) not in (int, float) or not 0 <= tolerance <= sys.float_info.max):
            raise ValueError("Invalid reference name or tolerance.")
        pin = checkpoint(item["link"])
        if "for_link" in item:
            target = checkpoint(item["for_link"])
            valid = (pin["adapter"] == target["adapter"] and
                     {f["digest"] for f in pin["files"]} != {f["digest"] for f in target["files"]})
        else:
            target = item["for_sha256"]
            valid = (isinstance(target, str) and re.fullmatch("[0-9a-f]{64}", target)
                     and pin["adapter"] == "numpy-mlp" and pin["files"][0]["digest"] != "sha256:" + target)
        if not valid or any(r.summary["name"].casefold() == name.casefold() and r.target == target for r in references):
            raise ValueError("Choose distinct compatible checkpoints and unique pairing names.")
        references.append(SharedReference(target, {"name": name, "tolerance": tolerance, "manifest": pin}))
    return references


def choices(references, model, selection, capabilities):
    available = []
    for item in references:
        if isinstance(item, SharedReference):
            if item.matches(model):
                available.append(item)
            continue
        try:
            if item.target:
                if (model.get("model_type") == "vla" and model["name"] == item.target["name"]
                        and (model.get("sha256") or content_sha256(item.target["path"])) == item.for_sha256
                        and content_sha256(item.model["path"]) == item.summary["sha256"]):
                    available.append(item)
                continue
            if "model_type" in model or model.get("sha256") != item.for_sha256:
                continue
            with open(item.model["path"], "rb") as file:
                data = file.read(MAX_MODEL_BYTES + 1)
            if len(data) > MAX_MODEL_BYTES or hashlib.sha256(data).hexdigest() != item.summary["sha256"]:
                continue
            count, inputs = policy_inputs(data)
            if count == model["joint_count"] and set(inputs) <= capabilities:
                available.append(item)
        except (OSError, ValueError):
            continue
    summaries = [item.summary for item in available]
    if len({r["name"].casefold() for r in summaries}) != len(summaries):
        raise RequestError(409, "A reference name is ambiguous. Ask an admin to review the pairing.")
    selected = available[0] if len(available) == 1 else None
    if "reference" in selection:
        selected = next((item for item in available if item.summary["name"] == selection["reference"]), None)
        if not selected:
            if available:
                raise RequestError(400, question(model, summaries))
            raise RequestError(400, "Choose a verified reference for this model.")
    return summaries, selected

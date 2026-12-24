"""Plugins added as folders (spec 1): each has a manifest.json that says what it is, and its files beside it.

Only the repo's own plugin folders are searched. Plugin code is trusted and not sandboxed (ADR 0008).
"""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MANIFEST = "manifest.json"


def plugin_folders(root):
    """The plugin folders under `root`, in order of name; a folder without a manifest is not one."""
    root = Path(root)
    return [folder for folder in sorted(root.iterdir()) if (folder / MANIFEST).is_file()] if root.is_dir() else []


def read_manifest(folder, fields):
    """(the manifest in `folder`, its path for messages). Raises ValueError if it can't be read or lacks a field."""
    where = str(folder / MANIFEST)
    try:
        manifest = json.loads((folder / MANIFEST).read_text())
    except (OSError, ValueError) as error:
        raise ValueError(f"{where}: cannot read manifest: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"{where}: the manifest must be a JSON object")
    missing = [key for key in fields if key not in manifest]
    if missing:
        raise ValueError(f"{where}: manifest is missing {', '.join(missing)}")
    return manifest, where

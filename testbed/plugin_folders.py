"""Plugins added as folders (spec 1): each has a manifest.json that says what it is, and its files beside it.

Only the repo's own plugin folders are searched. Plugin code is trusted and not sandboxed (ADR 0008).
A broken plugin is skipped: the others work, and whoever needs it is told what is wrong with it, also when it is
broken only where a run takes place (`request.check_model_loaded`).
"""
import json
import os
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parent.parent
MANIFEST = "manifest.json"


class BrokenPlugin(NamedTuple):
    folder: Path
    name: str  # as its manifest says, or its folder's name if the manifest can't be read
    problem: str  # names the folder, the file and what is wrong
    error: Exception  # what was raised; for its author, it leads to the line of code


class Plugins(dict):
    """The plugins of one kind by name, and the folders that were skipped (`broken`)."""

    def __init__(self, plugins=(), broken=()):
        super().__init__(plugins)
        self.broken = list(broken)


def broken_among(plugins):
    """The folders that were skipped when these plugins were loaded; a plain dict of plugins has none."""
    return getattr(plugins, "broken", [])


def why_broken(plugins, name):
    """What is wrong with the skipped plugin of this name (or in a folder of this name); None if there is none."""
    for plugin in broken_among(plugins):
        if name in (plugin.name, plugin.folder.name):
            return plugin.problem
    return None


def plugin_folders(root):
    """The plugin folders under `root`, in order of name; a folder without a manifest is not one."""
    return [folder for folder in sorted(Path(root).iterdir()) if _has_manifest(folder)]


def _has_manifest(folder):
    """Whether there is a manifest, even one that can't be read: its plugin is broken, not absent."""
    try:
        os.lstat(folder / MANIFEST)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:  # the folder may not be looked into
        return True
    return True


def load_plugins(folders, load, built_in=()):
    """The `built_in` plugins of one kind, and those that `load(folder)` gives for each folder as (name, plugin).

    A folder is skipped if `load` raises, or if its name is taken: a built-in plugin keeps its name, and of two added
    ones that share a name neither is loaded, since the testbed can't know which one is meant. Names that differ only
    in capital letters or in spaces around them are the same name.
    """
    plugins = Plugins(built_in, broken_among(built_in))
    taken = {_same(name) for name in [*plugins, *(plugin.name for plugin in plugins.broken)]}
    names = {folder: _name(folder, None) for folder in folders}
    for folder in folders:
        try:
            _check_name(folder, names, taken)  # before any of its code runs
            check_links(folder)
            name, plugin = load(folder)
        except Exception as error:  # whatever is wrong with one plugin must not stop the others
            problem = str(error) if str(folder) in str(error) else f"{folder / MANIFEST}: {error!r}"
            plugins.broken.append(BrokenPlugin(folder, _name(folder, folder.name), problem, error))
        else:
            plugins[name] = plugin
    return plugins


def _name(folder, otherwise):
    """The name in the folder's manifest, or `otherwise` if it can't be read."""
    try:
        return read_manifest(folder, ["name"])[0]["name"]
    except ValueError:
        return otherwise


def _same(name):
    return name.strip().casefold()


def _check_name(folder, names, taken):
    name = names[folder]
    if name is None:
        return  # its manifest can't be read; loading it says why
    if _same(name) in taken:
        raise ValueError(f"{folder / MANIFEST}: the name '{name}' belongs to a built-in one; give yours another name")
    sharing = [str(other) for other in names if names[other] is not None and _same(names[other]) == _same(name)]
    if len(sharing) > 1:
        raise ValueError(f"{folder / MANIFEST}: the name '{name}' is used by {' and '.join(sharing)}, so neither is "
                         "loaded; give each its own name")


def check_links(folder):
    """Raise ValueError if the plugin's folder, or a link in it, leads outside: only what is in the folder is the plugin."""
    inside = folder.resolve()
    if inside.parent != folder.parent.resolve():
        raise ValueError(f"{folder}: this link leads outside the plugin folders")
    for parent, folders, files in os.walk(folder):
        for name in folders + files:
            path = Path(parent) / name
            if path.is_symlink() and inside not in path.resolve().parents:
                raise ValueError(f"{path}: this link leads outside the plugin's folder")


def read_manifest(folder, fields):
    """(the manifest in `folder`, its path for messages). Raises ValueError if it can't be read, lacks one of these
    fields or has no proper name."""
    where = str(folder / MANIFEST)
    try:
        manifest = json.loads((folder / MANIFEST).read_text())
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f"{where}: cannot read manifest: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"{where}: the manifest must be a JSON object")
    missing = [key for key in fields if key not in manifest]
    if missing:
        raise ValueError(f"{where}: manifest is missing {', '.join(missing)}")
    if not (isinstance(manifest["name"], str) and manifest["name"].strip()):
        raise ValueError(f"{where}: manifest field 'name' must be text")
    return manifest, where

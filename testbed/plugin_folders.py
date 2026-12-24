"""Plugins added as folders (spec 1): each has a manifest.json that says what it is, and its files beside it.

Only the repo's own plugin folders are searched. Plugin code is trusted and not sandboxed (ADR 0008).
A broken plugin is skipped: the others work, and whoever needs it is told what is wrong with it, also when it is
broken only where a run takes place (`request.check_model_loaded`).

The report of a run lists the added plugins it used, each with the hash of its folder. The whole folder counts,
compiled files too, since Python would run those. So the testbed never writes any into a plugin's folder.
"""
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

from .adapters import content_sha256

REPO = Path(__file__).resolve().parent.parent
MANIFEST = "manifest.json"


class BrokenPlugin(NamedTuple):
    folder: Path
    name: str  # as its manifest says, or its folder's name if the manifest can't be read
    problem: str  # names the folder, the file and what is wrong
    error: Exception  # what was raised; for its author, it leads to the line of code


class Plugins(dict):
    """The plugins of one kind by name, the folders that were skipped (`broken`) and what those that were added held
    when they were loaded (`added`)."""

    def __init__(self, plugins=(), broken=()):
        super().__init__(plugins)
        self.broken = list(broken)
        self.added = {}  # name -> (its folder, its `folder_files`); a built-in plugin has none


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

    From here on Python writes no compiled files in this process: a plugin may import its own files at any time.
    """
    sys.dont_write_bytecode = True
    plugins = Plugins(built_in, broken_among(built_in))
    taken = {_same(name) for name in [*plugins, *(plugin.name for plugin in plugins.broken)]}
    names = {folder: _name(folder, None) for folder in folders}
    for folder in folders:
        try:
            _check_name(folder, names, taken)  # before any of its code runs
            check_links(folder)
            files = folder_files(folder)
            name, plugin = load(folder)
        except Exception as error:  # whatever is wrong with one plugin must not stop the others
            problem = str(error) if str(folder) in str(error) else f"{folder / MANIFEST}: {error!r}"
            plugins.broken.append(BrokenPlugin(folder, _name(folder, folder.name), problem, error))
        else:
            plugins[name] = plugin
            plugins.added[name] = folder, files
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
        read_manifest(folder, ["name"])  # it can't be read: this says why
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


def folder_files(folder):
    """{path in the folder: SHA-256 of the file, or where a link points}, for everything in a plugin's folder."""
    def stop(error):
        raise error

    found = {}
    for parent, folders, files in os.walk(folder, onerror=stop):
        for path in (Path(parent) / name for name in folders + files):
            if path.is_symlink():
                content = f"link to {os.readlink(path)}"
            elif path.is_dir():
                continue
            elif path.is_file():
                content = content_sha256(path)
            else:
                raise ValueError(f"{path}: not a file, a folder or a link")
            found[path.relative_to(folder).as_posix()] = content
    return found


def files_sha256(files):
    """One hash for all of a plugin's `folder_files`."""
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def added_sha256(plugins, name):
    """The hash of the added plugin `name`; None for a built-in one. Raises ValueError if its folder changed since it
    was loaded: what would run is not what was loaded and checked."""
    if name not in getattr(plugins, "added", {}):  # a plain dict of plugins has none
        return None
    folder, files = plugins.added[name]
    try:
        now = folder_files(folder)
    except (OSError, ValueError) as error:
        raise ValueError(f"its folder changed since it was loaded: {error}. Restart the testbed to load it again") from error
    changed = sorted(path for path in {*files, *now} if files.get(path) != now.get(path))
    if changed:
        more = f" and {len(changed) - 3} more" if len(changed) > 3 else ""
        raise ValueError(f"its folder {folder} changed since it was loaded ({', '.join(changed[:3])}{more}). "
                         "Restart the testbed to load it again")
    return files_sha256(files)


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

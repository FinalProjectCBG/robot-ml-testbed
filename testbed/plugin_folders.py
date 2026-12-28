"""Plugins added as folders (spec 1): each has a manifest.json that says what it is, and its files beside it.

Only the repo's own plugin folders are searched. Plugin code is trusted and not sandboxed (ADR 0008).
A broken plugin is skipped: the others work, and whoever needs it is told what is wrong with it, also when it is
broken only where a run takes place (`request.why_model_missing`).

The report of a run lists the added plugins it used, each with the hash of its folder. The whole folder counts,
compiled files too, since Python would run those. So neither the testbed nor the programs it starts write any there.
"""
import hashlib
import inspect
import json
import os
import sys
from pathlib import Path
from typing import NamedTuple

from . import secrets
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
        self.added = {}  # name -> (its folder, its `folder_files`); a plugin given as `built_in` has none


def broken_among(plugins):
    """The folders that were skipped when these plugins were loaded; a plain dict of plugins has none."""
    return getattr(plugins, "broken", [])


def why_broken(plugins, name):
    """What is wrong with the skipped plugin of this name (or in a folder of this name); None if there is none."""
    for plugin in broken_among(plugins):
        if name in (plugin.name, plugin.folder.name):
            return plugin.problem
    return None


def check_call(function, description, *args, **kwargs):
    """Check the actual runner call without invoking the plugin or starting a provider."""
    if (inspect.iscoroutinefunction(function) or inspect.isasyncgenfunction(function)
            or inspect.isgeneratorfunction(function)):
        raise ValueError(f"{description} must be synchronous and return a result without yielding")
    try:
        inspect.signature(function).bind(*args, **kwargs)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{description}: {error}") from error


def check_method(path, cls, name, count, *, on_class=False, **kwargs):
    """Bind dummy arguments, accounting for the receiver on ordinary instance methods."""
    method = getattr(cls, name, None)
    if not callable(method):
        raise ValueError(f"{path}: class {cls.__name__} needs a '{name}' method")
    if not on_class and inspect.isfunction(inspect.getattr_static(cls, name)):
        count += 1
    check_call(method, f"{path}: class {cls.__name__} method '{name}'", *([None] * count), **kwargs)


def check_methods(path, cls, methods):
    """Runner hooks must finish on the calling thread. A coroutine can look like a successful check."""
    for name in methods:
        method = getattr(cls, name, None)
        if not callable(method):
            raise ValueError(f"{path}: class {cls.__name__} needs a '{name}' method")
        if inspect.iscoroutinefunction(method) or inspect.isasyncgenfunction(method):
            raise ValueError(f"{path}: class {cls.__name__} method '{name}' must be synchronous")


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


def load_plugin_root(root, load, built_in=()):
    """Discover additions under one trusted repo folder. Workers can omit unused plugin roots."""
    root = Path(root)
    try:
        if root.is_symlink():
            raise ValueError(f"a symbolic link cannot be the repository's {root.name} folder")
        folders = plugin_folders(root) if root.exists() else []
    except (OSError, ValueError) as error:
        plugins = load_plugins([], load, built_in)
        plugins.broken.append(BrokenPlugin(root, root.name, f"{root}: {error}", error))
        return plugins
    return load_plugins(folders, load, built_in)


def load_plugins(folders, load, built_in=()):
    """The `built_in` plugins of one kind, and those that `load(folder)` gives for each folder as (name, plugin).

    A folder is skipped if `load` raises, or if its name is taken: a built-in plugin keeps its name, and of two added
    ones that share a name neither is loaded, since the testbed can't know which one is meant. Names that differ only
    in capital letters or in spaces around them are the same name.

    From here on Python writes no compiled files in this process, nor in the programs it starts: a plugin may import
    its own files at any time.
    """
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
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
            # The same diagnostic goes to startup, API clients and the agent's next prompt.
            problem = secrets.Redactor(secrets.read_all()).text(problem)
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
    """Raise ValueError if the plugin's folder, or a link in it, leads outside: only what is in the folder is the plugin.

    Nor may a link go out and come back in: it would depend on what is outside, and lead elsewhere in a copy."""
    inside = folder.resolve()
    if inside.parent != folder.parent.resolve():
        raise ValueError(f"{folder}: this link leads outside the plugin folders")
    for parent, folders, files in os.walk(folder):
        for name in folders + files:
            path = Path(parent) / name
            if not path.is_symlink():
                continue
            if inside not in path.resolve().parents:
                raise ValueError(f"{path}: this link leads outside the plugin's folder")
            if _goes_out(path, inside):
                raise ValueError(f"{path}: this link names a path outside the plugin's folder; make it a relative one "
                                 "that stays inside")


def _goes_out(link, inside):
    """Whether the path that the link names leaves the folder `inside` at any step, also through other links."""
    at = link.parent.resolve()
    for part in Path(os.readlink(link)).parts:  # the first part of an absolute path is the root itself
        at = (at / part).resolve()
        if at != inside and inside not in at.parents:
            return True
    return False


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


def loaded_sha256(plugins, name):
    """The hash that the folder of the added plugin `name` had when it was loaded; None for a built-in one."""
    added = getattr(plugins, "added", {})  # a plain dict of plugins has none
    return files_sha256(added[name][1]) if name in added else None


def added_sha256(plugins, name):
    """As `loaded_sha256`, but raises ValueError if the folder changed since the plugin was loaded: what would run is
    not what was loaded and checked."""
    if loaded_sha256(plugins, name) is None:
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


RUNTIME_SECTIONS = {"docker": ("image", "dockerfile", "network", "timeout", "gpus", "variants")}


def check_runtime_section(folder, section, where):
    """The manifest's optional `runtime` section: settings for a model run or a simulator probe."""
    if not isinstance(section, dict):
        raise ValueError(f"{where}: manifest field 'runtime' must be an object")
    for name, settings in section.items():
        if name not in RUNTIME_SECTIONS:
            raise ValueError(f"{where}: manifest field 'runtime' names unknown runtime '{name}'")
        if not isinstance(settings, dict) or set(settings) - set(RUNTIME_SECTIONS[name]):
            raise ValueError(f"{where}: 'runtime.{name}' may set only {', '.join(RUNTIME_SECTIONS[name])}")
        _check_runtime_settings(folder, name, settings, where)
        variants = settings.get("variants", {})
        if not isinstance(variants, dict):
            raise ValueError(f"{where}: 'runtime.{name}.variants' must map variant names to settings")
        for variant, overrides in variants.items():
            allowed = set(RUNTIME_SECTIONS[name]) - {"variants"}
            if not isinstance(overrides, dict) or set(overrides) - allowed:
                raise ValueError(f"{where}: 'runtime.{name}.variants.{variant}' may set only {', '.join(sorted(allowed))}")
            _check_runtime_settings(folder, f"{name}.variants.{variant}", overrides, where)


def _check_runtime_settings(folder, name, settings, where):
    """One runtime's settings (or one image variant's): image, dockerfile, flags and timeout."""
    if "image" in settings and not (isinstance(settings["image"], str) and settings["image"]):
        raise ValueError(f"{where}: 'runtime.{name}.image' must be an image name")
    for flag in ("network", "gpus"):
        if flag in settings and not isinstance(settings[flag], bool):
            raise ValueError(f"{where}: 'runtime.{name}.{flag}' must be true or false")
    timeout = settings.get("timeout", 1)
    if not (isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and timeout > 0):
        raise ValueError(f"{where}: 'runtime.{name}.timeout' must be a positive number of seconds")
    if "dockerfile" in settings:
        path = (folder / str(settings["dockerfile"])).resolve()
        if folder.resolve() not in path.parents:
            raise ValueError(f"{where}: 'runtime.{name}.dockerfile' must be inside the plugin folder")
        if not path.is_file():
            raise ValueError(f"{where}: 'runtime.{name}.dockerfile' not found: {settings['dockerfile']}")

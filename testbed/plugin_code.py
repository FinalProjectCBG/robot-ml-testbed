"""Importing the Python code that a plugin folder brings, for every kind of plugin (spec 1).

The code is trusted and not sandboxed (ADR 0008). It runs in the testbed's own process, next to that of other plugins,
where Python keeps one module per name. So a plugin's helper files would be mixed up with another's of the same name.
"""
import hashlib
import importlib.machinery
import importlib.util
import sys
from pathlib import Path

from .plugin_folders import folder_files

_FOLDERS = {}  # a plugin folder that code was imported from -> its `code_files` when it was last loaded
SUFFIXES = tuple(importlib.machinery.all_suffixes())  # what Python can import: .py, .pyc and compiled extensions


def code_files(folder):
    """{path in the folder: SHA-256} of the files that Python could import; `__pycache__` only repeats them."""
    return {name: sha256 for name, sha256 in folder_files(folder).items()
            if name.endswith(SUFFIXES) and "__pycache__" not in name.split("/")}


def note_folder(folder, files):
    """Remember these `code_files` of a plugin's folder: True if they changed since code was last imported from it."""
    inside = folder.resolve()
    edited = _FOLDERS.get(inside, files) != files
    _FOLDERS[inside] = files
    return edited


def import_code(folder, path, where):
    """Run the plugin's file `path` as a new module: (the module, the paths of the folder's other files it imported).

    The files it imports are its own: those of another plugin with the same names are forgotten first, and a plugin
    that gets another one's file all the same is refused (ValueError). `where` is the file to name in messages.
    """
    inside, files = folder.resolve(), code_files(folder)
    note_folder(folder, files)
    own = {part.partition(".")[0] for name in files for part in name.split("/")}
    for name in _modules_from_plugins(own):  # those of another plugin, or of this one before it was edited
        del sys.modules[name]
    importlib.invalidate_caches()
    name = f"testbed_plugin_{hashlib.sha256(str(path).encode()).hexdigest()[:16]}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = sys.modules[name] = importlib.util.module_from_spec(spec)  # dataclasses look their module up there
    shown = path.relative_to(inside).as_posix()
    try:
        spec.loader.exec_module(module)
    except (Exception, SystemExit) as error:
        del sys.modules[name]
        raise ValueError(f"{where}: plugin code '{shown}' failed to load: {error!r}") from error
    imported = _modules_from_plugins(own)
    for name, file in imported.items():
        if inside not in file.parents:
            raise ValueError(f"{where}: plugin code '{shown}' would run another plugin's code: its '{name}' "
                             f"came from {file}. Put the plugin's own folder first in sys.path")
    return module, [file.relative_to(inside).as_posix() for file in imported.values()]


def _modules_from_plugins(names):
    """{module name: its file} for the imported modules that came from a plugin's folder and have one of these names."""
    found = {}
    for name, module in list(sys.modules.items()):
        if name.partition(".")[0] in names:
            file = getattr(module, "__file__", None) or next(iter(getattr(module, "__path__", ())), None)
            if file is not None and not _FOLDERS.keys().isdisjoint(Path(file).resolve().parents):
                found[name] = Path(file).resolve()
    return found

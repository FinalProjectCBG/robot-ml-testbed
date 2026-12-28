"""Importing the Python code that a plugin folder brings, for every kind of plugin (spec 1).

The code is trusted and not sandboxed (ADR 0008). It runs in the testbed's own process, next to that of other plugins,
where Python keeps one module per name. So a plugin's helper files would be mixed up with another's of the same name.
"""
import hashlib
import importlib.machinery
import importlib.util
import sys
import threading
from pathlib import Path

from .plugin_folders import folder_files

_FOLDERS = {}  # a plugin folder that code was imported from -> its `code_files` when it was last loaded
_HELPERS = {}  # a plugin folder -> {module name: module} of its other files that its code imported when it was loaded
_LOCK = threading.RLock()  # Python's modules belong to the whole process
SUFFIXES = tuple(importlib.machinery.all_suffixes())  # what Python can import: .py, .pyc and compiled extensions


def code_files(folder):
    """{path in the folder: SHA-256} of the files that Python could import; `__pycache__` only repeats them."""
    return {name: sha256 for name, sha256 in folder_files(folder).items()
            if name.endswith(SUFFIXES) and "__pycache__" not in name.split("/")}


def note_folder(folder, files):
    """Remember these `code_files` of a plugin's folder: True if they changed since code was last imported from it.

    Its modules from before the change are forgotten, so that the new files run."""
    inside = folder.resolve()
    with _LOCK:
        before, _FOLDERS[inside] = _FOLDERS.get(inside, files), files
        if before != files:
            _HELPERS.pop(inside, None)
            for name, file in _modules_from_plugins(_names({**before, **files})).items():
                if inside in file.parents:
                    del sys.modules[name]
        return before != files


def import_code(folder, path, where):
    """Run the plugin's file `path` as a new module: (the module, the paths of the folder's other files it imported).

    The files it imports are its own: another plugin's modules with the same names make way for them. They run once, and
    again only when the folder was edited. A plugin that gets another one's file all the same is refused (ValueError).
    `where` is the file to name in messages.
    """
    inside, files = folder.resolve(), code_files(folder)
    shown = path.relative_to(inside).as_posix()
    with _LOCK:
        note_folder(folder, files)
        own = _names(files)
        for name, file in _modules_from_plugins(own).items():
            if inside not in file.parents:
                del sys.modules[name]
        sys.modules.update(_HELPERS.get(inside, {}))
        importlib.invalidate_caches()
        name = f"testbed_plugin_{hashlib.sha256(str(path).encode()).hexdigest()[:16]}"
        spec = importlib.util.spec_from_file_location(name, path)
        module = sys.modules[name] = importlib.util.module_from_spec(spec)  # dataclasses look their module up there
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
        _HELPERS[inside] = {name: sys.modules[name] for name in imported}
        return module, [file.relative_to(inside).as_posix() for file in imported.values()]


def _names(files):
    """The names under which Python could import these files of a folder, or the folders they are in."""
    return {part.partition(".")[0] for name in files for part in name.split("/")}


def _modules_from_plugins(names):
    """{module name: its file} for the imported modules that came from a plugin's folder and have one of these names."""
    found = {}
    for name, module in list(sys.modules.items()):
        if name.partition(".")[0] in names:
            file = getattr(module, "__file__", None) or next(iter(getattr(module, "__path__", ())), None)
            if file is not None and not _FOLDERS.keys().isdisjoint(Path(file).resolve().parents):
                found[name] = Path(file).resolve()
    return found

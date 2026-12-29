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
            for name, file in _modules_from_plugins(_names(inside, {**before, **files})).items():
                if _within(inside, file):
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
        own = _names(inside, files)
        for name, file in _modules_from_plugins(own).items():
            if not _within(inside, file):
                del sys.modules[name]
        sys.modules.update(_HELPERS.get(inside, {}))
        importlib.invalidate_caches()
        name = f"testbed_plugin_{hashlib.sha256(str(path).encode()).hexdigest()[:16]}"
        spec = importlib.util.spec_from_file_location(name, path)
        module = sys.modules[name] = importlib.util.module_from_spec(spec)  # dataclasses look their module up there
        finder = _OtherPluginsLast(inside, own)
        paths = importlib.machinery.PathFinder
        sys.meta_path.insert(sys.meta_path.index(paths) if paths in sys.meta_path else len(sys.meta_path), finder)
        try:
            spec.loader.exec_module(module)
        except (Exception, SystemExit) as error:
            del sys.modules[name]
            raise ValueError(f"{where}: plugin code '{shown}' failed to load: {error!r}") from error
        finally:
            sys.meta_path.remove(finder)
        imported = _modules_from_plugins(own)
        for name, file in imported.items():
            if not _within(inside, file):
                raise ValueError(f"{where}: plugin code '{shown}' would run another plugin's code: its '{name}' came "
                                 f"from {file}. Put the plugin's own folder first in sys.path, or rename its own file")
        _HELPERS[inside] = {name: sys.modules[name] for name in imported}
        return module, [file.relative_to(inside).as_posix() for file in imported.values()]


class _OtherPluginsLast:
    """Finds a plugin's modules, while its code is loaded, as if no other plugin's folder were in Python's path.

    What it doesn't find, Python looks for as usual. It goes into `sys.meta_path`, and leaves other threads alone."""

    def __init__(self, inside, names):
        self.names, self.thread = names, threading.get_ident()
        self.others = [folder for folder in _FOLDERS if folder != inside]

    def find_spec(self, name, path=None, target=None):
        if path is not None or name not in self.names or threading.get_ident() != self.thread:
            return None
        entries = [entry for entry in sys.path
                   if not any(_within(other, Path(entry).resolve()) for other in self.others)]
        return importlib.machinery.PathFinder.find_spec(name, entries, target)


def _within(folder, file):
    return file == folder or folder in file.parents


def _names(inside, files):
    """The names under which Python could import these files of a folder, the folders they are in, or the folder."""
    return {inside.name} | {part.partition(".")[0] for name in files for part in name.split("/")}


def _modules_from_plugins(names):
    """{module name: its file} for the imported modules that came from a plugin's folder and have one of these names."""
    found = {}
    for name, module in list(sys.modules.items()):
        if name.partition(".")[0] in names:
            file = getattr(module, "__file__", None) or next(iter(getattr(module, "__path__", ())), None)
            if file is not None:
                file = Path(file).resolve()
                if any(_within(folder, file) for folder in _FOLDERS):
                    found[name] = file
    return found

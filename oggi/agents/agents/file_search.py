"""Bounded read-only discovery of local names, with workspace-relative defaults."""
import os
import re
import stat
from fnmatch import fnmatchcase
from itertools import islice
from pathlib import Path

from .instructions import codex_home

_AGENT_DIRS = {".codex", ".agents", ".claude", ".config"}
_SKIP = {"node_modules", "__pycache__", "site-packages", "target"}
_COMPRESSED = (".gz", ".bgz", ".bgzf", ".xz", ".bz2")


def _directory(workspace, directory):
    if not isinstance(directory, (str, Path)) or "\0" in str(directory):
        raise ValueError("Supply a local directory path.")
    # Only expand the documented app root. Arbitrary environment variables can
    # contain credentials and must not be substituted into model-visible errors.
    alias = re.fullmatch(r"(?:\$CODEX_HOME|\$\{CODEX_HOME\}|%CODEX_HOME%)(?:[/\\](.*))?", str(directory))
    try:
        path = (codex_home() / (alias[1] or "") if alias else
                workspace / Path(directory).expanduser()).resolve(strict=True)
    except RuntimeError as exc:
        raise ValueError("Could not resolve directory path.") from exc
    if not stat.S_ISDIR(path.stat().st_mode):
        raise NotADirectoryError(f"Not a directory: {path}")
    return path


def _display(path, workspace):
    return str(path.relative_to(workspace) if path.is_relative_to(workspace) else path)


def _priority(path, home_route, skill_route):
    # Reach the home directory and skill folders before a large tree consumes
    # the traversal budget. Never follow directory links encountered in a walk.
    if path in skill_route:
        return 0
    if path in home_route:
        return 1
    if path.name == "skills" or path.name in _AGENT_DIRS:
        return 2
    return 3


def find_files(workspace, directory, patterns, cancel):
    if not isinstance(patterns, list) or not 1 <= len(patterns) <= 32 or not all(
        isinstance(p, str) and 0 < len(p) <= 256 and "\0" not in p for p in patterns
    ):
        raise ValueError("Supply 1 to 32 filename patterns, such as *.fna* and *.gff*.")
    workspace = workspace.resolve()
    root = _directory(workspace, directory)
    home = Path.home().resolve()
    skills = (codex_home() / "skills").resolve()
    skill_route = {skills, *skills.parents}
    home_route = {home, *home.parents}
    globs = [p.lower().replace("\\", "/") for p in patterns]
    basenames = [p for p in globs if "/" not in p]
    paths = [p for p in globs if "/" in p]
    hidden = any(p.rsplit("/", 1)[-1].startswith(".") for p in globs)
    matches, directories = [], []
    skipped = visited = 0

    def on_error(error):
        nonlocal skipped
        if error.filename and Path(error.filename) == root:
            raise error
        skipped += 1

    def result(truncated):
        return {"files": matches, "directories": directories, "truncated": truncated,
                "unreadable_directories": skipped}

    def match(name, path):
        if name.startswith(".") and not hidden:
            return False
        lower = name.lower()
        unpacked = next((lower[:-len(s)] for s in _COMPRESSED if lower.endswith(s)), lower)
        if any(fnmatchcase(lower, pat) or fnmatchcase(unpacked, pat) for pat in basenames):
            return True
        if paths:
            relative = path.relative_to(root).as_posix().lower()
            return any(fnmatchcase(relative, p) or fnmatchcase(relative, p.removeprefix("**/"))
                       for p in paths)
        return False

    if cancel.is_set():
        raise InterruptedError("Cancelled")
    for folder, dirs, files in os.walk(root, onerror=on_error, followlinks=False):
        if cancel.is_set():
            raise InterruptedError("Cancelled")
        visited += 1
        if visited > 8000:
            return result(True)
        base = Path(folder)
        children = []
        for name in dirs:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            child = base / name
            priority = _priority(child, home_route, skill_route)
            if child.is_symlink() or (hasattr(child,"is_junction") and child.is_junction()):
                continue
            if name.lower() in basenames:
                if len(directories) == 40:
                    return result(True)
                directories.append(_display(child, workspace))
            if priority > 1:
                if name.startswith(".") and name not in _AGENT_DIRS and name.lower() not in basenames:
                    continue
                if name in _SKIP or (base == home and name == "Library"):
                    continue
            children.append((priority, name))
        dirs[:] = [name for _,name in sorted(children)]
        for name in sorted(files):
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            file = base / name
            if not match(name, file) or file.is_symlink() or not file.is_file():
                continue
            if len(matches) == 80:
                return result(True)
            matches.append(_display(file, workspace))
    return result(False)


def list_directory(workspace, directory):
    path = _directory(workspace.resolve(), directory)
    entries = sorted(islice((p.name + (os.sep if p.is_dir() else "") for p in path.iterdir()
                             if not p.name.startswith(".") or p.name in _AGENT_DIRS), 201))
    return entries[:200], len(entries) > 200

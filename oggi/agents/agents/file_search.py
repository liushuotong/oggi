"""Bounded, read-only discovery of filenames inside the analysis workspace."""
import os
from fnmatch import fnmatchcase
from pathlib import Path


def find_files(workspace, directory, patterns, cancel):
    if not isinstance(patterns, list) or not 1 <= len(patterns) <= 32 or not all(
        isinstance(p, str) and 0 < len(p) <= 128 and "/" not in p and os.sep not in p for p in patterns
    ):
        raise ValueError("Supply 1 to 32 filename patterns, such as *.fna* and *.gff*.")
    workspace = workspace.resolve()
    root = (workspace / Path(directory).expanduser()).resolve()
    if not root.is_relative_to(workspace) or not root.is_dir():
        raise ValueError("Choose a directory within this workspace.")
    globs = [p.lower() for p in patterns]
    matches = []
    skipped = 0
    visited = 0
    def on_error(_):
        nonlocal skipped
        skipped += 1

    for folder, dirs, files in os.walk(root, onerror=on_error):
        if cancel.is_set():
            raise InterruptedError("Cancelled")
        base = Path(folder)
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in
                         {"node_modules", "__pycache__", "site-packages", "target"}
                         and not (base == Path.home() and d == "Library"))
        visited += 1
        if visited > 8000:
            return {"files": matches, "truncated": True, "unreadable_directories": skipped}
        for name in sorted(files):
            lower = name.lower()
            unpacked = lower
            for suffix in (".gz", ".bgz", ".bgzf", ".xz", ".bz2"):
                if lower.endswith(suffix):
                    unpacked = lower[:-len(suffix)]
                    break
            if name.startswith(".") or not any(fnmatchcase(lower, pat) or fnmatchcase(unpacked, pat)
                                               for pat in globs):
                continue
            file = base / name
            if file.is_symlink() or not file.is_file():
                continue
            if len(matches) == 80:
                return {"files": matches, "truncated": True, "unreadable_directories": skipped}
            matches.append(str(file.relative_to(workspace)))
    return {"files": matches, "truncated": False, "unreadable_directories": skipped}


def list_directory(workspace, directory):
    from itertools import islice
    workspace = workspace.resolve()
    path = (workspace / Path(directory).expanduser()).resolve()
    if not path.is_relative_to(workspace) or not path.is_dir():
        raise ValueError("Choose a directory within this workspace.")
    entries = sorted(islice((p.name + (os.sep if p.is_dir() else "") for p in path.iterdir()
                             if not p.name.startswith(".")), 201))
    return entries[:200], len(entries) > 200

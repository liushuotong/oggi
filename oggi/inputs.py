"""Assembly manifest and input filename handling."""
import csv
import os
from pathlib import Path


def _stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def _input_file(value, directory, workspace):
    path = Path(value).expanduser()
    if path.is_absolute():
        return str(path)
    candidates = {p.resolve() for p in (directory / path, workspace / path) if p.is_file()}
    if len(candidates) > 1:
        raise ValueError(f"Ambiguous manifest path {value!r}. Specify the absolute path.")
    return str(next(iter(candidates), directory / path))


def load_manifest(manifest_path, *, workspace=None):
    """Accept reduce's working-directory paths and portable manifest-relative paths."""
    workspace = Path.cwd() if workspace is None else Path(workspace)
    path = (workspace / manifest_path).resolve()
    rows = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for number, fields in enumerate(csv.reader(fh, delimiter="\t"), 1):
            if not fields or (not rows and fields[:3] == ["assembly", "pep", "bed"]):
                continue
            if len(fields) < 3 or not all(fields[:3]):
                raise ValueError(f"{path} line {number}: expected assembly, pep and bed separated by tabs")
            assembly, pep, bed = fields[:3]
            if assembly in seen:
                raise ValueError(f"duplicate assembly name: {assembly}")
            seen.add(assembly)
            rows.append({"assembly": assembly,
                         "pep": _input_file(pep, path.parent, workspace),
                         "bed": _input_file(bed, path.parent, workspace)})
    if not rows:
        raise ValueError(f"No assemblies in {path}")
    return rows

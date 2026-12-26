"""OGGI file contract for the optional Rust table executable."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

from .utilities import _output


def executable():
    name = "oggi-tables.exe" if os.name == "nt" else "oggi-tables"
    override = os.environ.get("OGGI_TABLES_BIN")
    if override:
        choices = [Path(override).expanduser()]
    else:
        folder = Path(__file__).resolve().parent
        choices = [folder / "tables_rs" / "target" / "release" / name,
                   folder.parents[1] / "bin" / name, Path(sys.executable).parent / name]
        on_path = shutil.which(name)
        if on_path:
            choices.append(Path(on_path))
    for path in choices:
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def backend(args):
    mode = getattr(args, "backend", "rust")
    if mode == "python":
        return None
    binary = executable()
    if binary is None and mode == "rust":
        raise ValueError("Missing oggi-tables. Build the Rust table tools or set OGGI_TABLES_BIN to the absolute executable path.")
    return binary


def _parser(sub, name, description):
    parser = sub.add_parser(name, help=description, description=description)
    parser.add_argument("--input", required=True, help="Source file")
    parser.add_argument("-o", "--output", required=True, help="New output file (never overwritten)")
    parser.set_defaults(func=run, utility=name)
    return parser


def add_excel(sub):
    parser = _parser(sub, "excel-to-tab", "Export XLSX cell values to UTF-8 TSV without recalculating formulas.")
    parser.add_argument("--sheet", default="", help="Exact worksheet name (default: first sheet)")
    return parser


def add_batch(sub):
    parser = _parser(sub, "batch-sub", "Replace literals in UTF-8 text, leftmost first, ties by rule order. No cascading.")
    parser.add_argument("--rules", required=True, help="TSV with from and to headers. Unique nonempty single-line patterns.")
    parser.add_argument("--preview", action="store_true", help="Write a TSV of match counts instead of substituted text")
    return parser


def run(args):
    try:
        binary = backend(args)
        if args.utility == "table-join":
            if binary is None:
                from . import utilities
                return utilities.run(args)
            extra = [args.right, args.key]
        elif args.utility == "batch-sub":
            extra = [args.rules, "preview" if args.preview else "replace"]
        else:
            extra = [args.sheet]
        sources = [args.input] if args.utility == "excel-to-tab" else [args.input, extra[0]]
        for path in sources:
            if not Path(path).is_file():
                raise ValueError(f"Missing input file: {path}")
        with _output(args.output) as out:
            proc = subprocess.run([str(binary), args.utility, args.input, *extra],
                                  stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE)
            if proc.returncode:
                raise ValueError(proc.stderr.decode("utf-8", "replace").strip() or f"Rust exit {proc.returncode}")
    except (ValueError, OSError) as exc:
        raise SystemExit(f"{args.utility}: {exc}") from None

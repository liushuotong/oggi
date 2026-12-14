"""Check declared file dependencies and direct executables before starting a plan."""
import importlib.util
import os
import shutil
from pathlib import Path

import oggi
from .plan import parse
from ..tools import registry as tools


def _check_family(item, workspace, produced, upstream, errors):
    tool = item["tool"]
    args = parse(oggi.command_parser(tool), item["args"])
    required = []
    if tool == "identify":
        if os.name != "nt" or importlib.util.find_spec("pyhmmer") is None:
            required.append("hmmsearch")
        if args.ref:
            required.append("diamond")
        elif args.require_reference:
            errors.append("--require-reference needs --ref")
    elif not args.blast:
        required.append("diamond")
    for program in required:
        if not shutil.which(program):
            errors.append(f"{program} was not found on PATH in the current environment")
    manifest = (workspace / args.manifest).resolve()
    if manifest in produced or not manifest.exists():
        return
    rows = oggi.load_manifest(manifest, workspace=workspace)
    for row in rows:
        for field in ("pep", "bed"):
            path = Path(row[field]).resolve()
            if path in produced:
                upstream.add(produced[path])
            elif not path.is_file():
                errors.append(f"Missing {field} for {row['assembly']}: {path}")


def inspect_plan(steps, workspace):
    produced = {}
    output_directories = {}
    issues = []
    dependencies = []
    for number, item in enumerate(steps, 1):
        upstream = set()
        errors = []
        try:
            tools.command(item["tool"], item["args"])
            if item["tool"] in ("identify", "subcoli"):
                _check_family(item, workspace, produced, upstream, errors)
            elif item["tool"] == "figure" and importlib.util.find_spec("matplotlib") is None:
                errors.append("Install matplotlib with the oggi[figures] extra.")
            elif item["tool"] == "paper-tables":
                dest = parse(oggi.command_parser("paper-tables"), item["args"]).output
                if (workspace / dest).exists() or (workspace / dest).resolve() in output_directories:
                    errors.append(f"Article directory already exists or is generated upstream: {dest}")
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(str(exc))
        for name in item["inputs"]:
            path = (workspace / name).resolve()
            if path in produced:
                upstream.add(produced[path])
            elif path in output_directories:
                upstream.update(output_directories[path])
            elif not path.exists():
                errors.append(f"Missing input: {name}")
        stdout = item.get("stdout")
        if stdout:
            path = (workspace / stdout).resolve()
            if path.exists() or path in produced:
                errors.append(f"Output already exists or is produced by an earlier step: {stdout}")
        for name in item["outputs"] + ([stdout] if stdout else []):
            path = (workspace / name).resolve()
            if name != stdout and item["tool"] in ("figure", "family-counts", "compare-loci"):
                if path.exists() or path in produced:
                    errors.append(f"Output already exists or is produced by an earlier step: {name}")
            produced[path] = number
            for parent in path.parents:
                output_directories.setdefault(parent, set()).add(number)
        issues.extend({"step": number, "tool": item["tool"], "message": error} for error in errors)
        dependencies.append(sorted(upstream))
    return {"status": "blocked" if issues else "ready", "issues": issues, "depends_on": dependencies}


def describe_readiness(report):
    lines = [f"Plan check: {report['status']}"]
    for number, upstream in enumerate(report["depends_on"], 1):
        if upstream:
            lines.append(f"Step {number} uses output from step(s) " + ", ".join(map(str, upstream)))
    lines.extend(f"Step {issue['step']} ({issue['tool']}): {issue['message']}" for issue in report["issues"])
    return "\n".join(lines)

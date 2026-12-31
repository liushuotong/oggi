"""Check declared file dependencies and direct executables before starting a plan."""
import importlib.util
import os
import shutil
import subprocess
from pathlib import Path

import oggi
from oggi.plugins import native_reports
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
    rust_files = set(tools.TABLE_COMMANDS) | {"table-join"}
    protected_outputs = rust_files | set(native_reports.PARSERS) | {"figure", "family-counts", "compare-loci", "genome-library"}
    produced = {}
    output_directories = {}
    issues = []
    dependencies = []
    for number, item in enumerate(steps, 1):
        upstream = set()
        errors = []
        try:
            tools.command(item["tool"], item["args"])
            if item["tool"] in rust_files:
                from oggi.plugins.rust_tables import backend
                from oggi.plugins.rust_suite import check_programs
                rust_args = parse(oggi.command_parser(item["tool"]), item["args"])
                backend(rust_args)
                if hasattr(rust_args, "utility"):
                    check_programs(rust_args)
                for name in item["inputs"] + item["outputs"]:
                    if not (workspace / name).resolve().is_relative_to(workspace.resolve()):
                        errors.append(f"Input and output files must be inside the workspace: {name}")
            if item["tool"] in native_reports.PARSERS:
                from ..agents import environment
                if environment.current()["mode"] == "bundled":
                    native_reports.executable()
                args = parse(oggi.command_parser(item["tool"]), item["args"])
                native_reports.check_output(item["tool"], workspace / args.output)
            elif item["tool"] == "tbtools-plugin":
                from ..agents import environment
                if item["tool"] in environment.legacy_commands():
                    # Validate in the same interpreter that will execute the
                    # adapter. The native desktop never imports its Java host.
                    code = ("import sys, oggi; from pathlib import Path; "
                            "from oggi.plugins.tbtools_plugins import prepare; "
                            "prepare(oggi.command_parser('tbtools-plugin').parse_args(sys.argv[1:]), Path.cwd())")
                    try:
                        result = subprocess.run([environment.current()["python"], "-I", "-B", "-c", code, *item["args"]],
                                                cwd=workspace, capture_output=True, timeout=30)
                    except subprocess.TimeoutExpired as exc:
                        raise ValueError("Conda TBtools validation timed out") from exc
                    if result.returncode:
                        raise ValueError("Check the selected Conda TBtools plugin, JDK, input files and output path")
                else:
                    from oggi.plugins.tbtools_plugins import prepare
                    prepare(parse(oggi.command_parser("tbtools-plugin"), item["args"]), workspace)
            elif item["tool"] in ("identify", "subcoli"):
                _check_family(item, workspace, produced, upstream, errors)
            elif item["tool"] == "busco":
                from oggi.phylogeny import busco
                args = parse(oggi.command_parser("busco"), item["args"])
                if getattr(args, "backend", None) == "pyhmmer":
                    executable = shutil.which(args.busco)
                    if not executable:
                        errors.append(f"BUSCO executable not found: {args.busco}")
                    else:
                        busco._backend(args.backend, args.mode, executable)
            elif item["tool"] == "research":
                args = parse(oggi.command_parser("research"), item["args"])
                if args.operation == "start":
                    from ..research import experiment
                    from ..research.command import configuration
                    from ..research.fusion import routes, validate
                    cfg = configuration()
                    validate(cfg)
                    for role, spec in routes(cfg).items():
                        client = spec["client"]
                        if role in ("author", "reviewer") and client == "command" and not shutil.which(spec["argv"][0]):
                            errors.append(f"Missing research client for {role}")
                    if importlib.util.find_spec("quickjs") is None:
                        errors.append("Missing quickjs dependency")
                    table = (workspace / args.data).resolve()
                    if not table.is_relative_to(workspace.resolve()):
                        errors.append("Study data must be inside the workspace")
                    elif table.exists() and table not in produced:
                        experiment.read_table(table)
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
            if name != stdout and item["tool"] in protected_outputs:
                if os.path.lexists(workspace / name) or path in produced:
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

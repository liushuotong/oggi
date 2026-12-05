"""Compose native OGGI workflows and run reviewed steps within one workspace."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import shlex
import signal
import subprocess
import tempfile

import oggi
from . import tools


def step(tool, args, inputs=(), outputs=(), stdout=None):
    return dict(tool=tool, args=list(map(str, args)), inputs=list(map(str, inputs)),
                outputs=list(map(str, outputs)), stdout=str(stdout) if stdout else None)


def recipe(words):
    p = argparse.ArgumentParser(prog="/workflow", add_help=False)
    p.add_argument("kind", choices=("family", "phylogeny", "combined"))
    p.add_argument("--manifest")
    p.add_argument("--gff-dir")
    p.add_argument("--genome-dir")
    p.add_argument("--hmm")
    p.add_argument("--ref")
    p.add_argument("--lineage")
    p.add_argument("--fast", action="store_true")
    p.add_argument("-t", "--threads", type=int, default=1)
    p.add_argument("-o", "--output", required=True)
    a = parse(p, words)
    if a.threads < 1:
        raise ValueError("threads must be positive")
    out = Path(a.output)
    family = out / "family"
    synteny = out / "synteny"
    busco = out / "busco"
    phylo = out / "species_tree"
    cluster = out / "cluster"
    tree = phylo / "05_astral/species_tree.treefile"
    threads = ["-t", str(a.threads)]
    steps = []
    if a.manifest:
        if a.gff_dir or a.genome_dir or a.fast:
            raise ValueError("Use an existing manifest or supply inputs for reduce.")
        manifest = a.manifest
    else:
        if not a.gff_dir or not a.genome_dir:
            raise ValueError("Supply --manifest or both --gff-dir and --genome-dir.")
        prepared = out / "processed"
        manifest = prepared / "assembly_manifest.tsv"
        args = ["--gff-dir", a.gff_dir, "--genome-dir", a.genome_dir, "-o", prepared]
        steps.append(step("reduce", args + (["--fast"] if a.fast else []),
                          [a.gff_dir, a.genome_dir], [manifest]))
    if a.kind in ("family", "combined"):
        if not a.hmm or not a.ref:
            raise ValueError("Family identification needs --hmm and --ref.")
        mapping, fasta = family / "gene_to_assembly.tsv", family / "gene_family.fa"
        pairs = str(synteny) + ".collinear_pairs.tsv"
        steps.extend([
            step("identify", ["--manifest", manifest, "--hmm", a.hmm, "--ref", a.ref, "-o", family, *threads],
                 [manifest, *a.hmm.split(","), *a.ref.split(",")], [mapping, fasta]),
            step("subcoli", ["--manifest", manifest, "--id-table", mapping, "-o", synteny, *threads],
                 [manifest, mapping], [pairs]),
        ])
    if a.kind in ("phylogeny", "combined"):
        if not a.lineage:
            raise ValueError("BUSCO needs --lineage (a versioned dataset or local dataset path).")
        bm = busco / "busco_manifest.tsv"
        steps.extend([
            step("busco", ["--manifest", manifest, "-m", "proteins", "-l", a.lineage, "-o", busco, *threads],
                 [manifest], [bm]),
            step("species-tree", ["--manifest", bm, "-o", phylo, *threads], [bm], [tree]),
        ])
    if a.kind in ("family", "combined"):
        args = ["-i", fasta, "--gene-map", mapping, "--collinear-pairs", pairs, "-M", "auto", "-o", cluster, *threads]
        inputs = [fasta, mapping, pairs]
        if a.kind == "combined":
            args.extend(["--species-tree", tree])
            inputs.append(tree)
        steps.append(step("cluster", args, inputs, [cluster / "selection.json"]))
    return steps


def parse(parser, args):
    def invalid(message):
        raise ValueError(f"{parser.prog}: {message}")
    parser.error = invalid
    if any(arg in ("-h", "--help") for arg in args):
        invalid("use /help TOOL to inspect usage")
    return parser.parse_args(args)


def validate(steps):
    if not isinstance(steps, list) or not steps:
        raise ValueError("A plan needs at least one step.")
    result = []
    for raw in steps:
        if not isinstance(raw, dict) or set(raw) - {"tool", "args", "inputs", "outputs", "stdout"}:
            raise ValueError("Invalid step fields.")
        tool = raw.get("tool")
        if tool not in tools.names():
            raise ValueError(f"Unknown tool: {tool}")
        for field in ("args", "inputs", "outputs"):
            value = raw.get(field, [] if field != "args" else None)
            if not isinstance(value, list) or any(not isinstance(v, str) or not v or "\0" in v for v in value):
                raise ValueError(f"{tool}: {field} must contain strings")
        dest = raw.get("stdout")
        if dest is not None and (not isinstance(dest, str) or not dest or "\0" in dest):
            raise ValueError(f"{tool}: invalid stdout file")
        inputs = list(raw.get("inputs", []))
        outputs = list(raw.get("outputs", []))
        if tool not in tools.EXTERNAL:
            args = parse(oggi.command_parser(tool), raw["args"])
            if tool == "cluster":
                selection = str(Path(args.output) / "selection.json")
                if selection not in outputs:
                    outputs.append(selection)
        if tool in ("blastp", "blastn", "blastx", "tblastn"):
            for flag, paths in (("-query", inputs), ("-subject", inputs), ("-out", outputs)):
                if flag in raw["args"]:
                    idx = raw["args"].index(flag) + 1
                    if idx >= len(raw["args"]):
                        raise ValueError(f"{tool}: {flag} needs a filename")
                    path = raw["args"][idx]
                    if path != "-" and path not in paths:
                        paths.append(path)
        result.append(step(tool, raw["args"], inputs, outputs, dest))
    return result


def display(s):
    prefix = [] if s["tool"] in tools.EXTERNAL else ["oggi"]
    cmd = shlex.join([*prefix, s["tool"], *s["args"]])
    return cmd + (" > " + shlex.quote(s["stdout"]) if s["stdout"] else "")


def write_record(path, record):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def execute(steps, workspace, cancel, progress):
    steps = validate(steps)
    run_root = workspace / ".oggi" / "agent-runs"
    run_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=run_root))
    record = {"workspace": str(workspace), "oggi_version": oggi.__version__, "status": "running",
              "steps": [dict(step, status="pending") for step in steps]}
    manifest = folder / "run.json"
    write_record(manifest, record)
    for i, item in enumerate(record["steps"], 1):
        temp = None
        try:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            for name in item["inputs"]:
                if not (workspace / name).exists():
                    raise ValueError(f"Missing input: {name}")
            outputs = [workspace / name for name in item["outputs"]]
            before = {p: p.stat() for p in outputs if p.exists()}
            argv = tools.command(item["tool"], item["args"])
            item.update(argv=argv, status="running", log=f"{i:02d}-{item['tool']}.log")
            write_record(manifest, record)
            progress(f"{i}/{len(steps)}  {display(item)}")
            with contextlib.ExitStack() as stack:
                log = stack.enter_context((folder / item["log"]).open("wb"))
                output = log
                if item["stdout"]:
                    dest = workspace / item["stdout"]
                    if dest.exists():
                        raise ValueError(f"Output already exists: {dest}")
                    output = stack.enter_context(tempfile.NamedTemporaryFile(dir=dest.parent, delete=False))
                    temp = Path(output.name)
                proc = subprocess.Popen(argv, cwd=workspace, stdin=subprocess.DEVNULL, stdout=output,
                                        stderr=log, start_new_session=True)
                while proc.poll() is None:
                    if cancel.wait(.1):
                        stop_process(proc)
                        raise InterruptedError("Cancelled")
                item["returncode"] = proc.returncode
                if proc.returncode:
                    raise ValueError(f"{item['tool']} exited {proc.returncode}. See {folder / item['log']}")
            if temp:
                os.link(temp, dest)
            for p in outputs:
                if not p.is_file() or (p in before and p.stat() == before[p]):
                    raise ValueError(f"Expected new or updated output: {p}")
            if item["tool"] == "cluster":
                selection_path = workspace / Path(parse(oggi.command_parser("cluster"), item["args"]).output) / "selection.json"
                selection = json.loads(selection_path.read_text())
                item["selection_status"] = selection["status"]
            item["status"] = "completed"
        except (ValueError, OSError) as exc:
            item.update(status="cancelled" if isinstance(exc, InterruptedError) else "failed", error=str(exc))
            record["status"] = item["status"]
            break
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
            write_record(manifest, record)
    else:
        record["status"] = "completed"
        write_record(manifest, record)
    return manifest, record


def stop_process(proc):
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=3)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()

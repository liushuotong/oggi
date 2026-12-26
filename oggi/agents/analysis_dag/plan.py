"""Define, validate and display ordered workflow steps."""
from pathlib import Path
import os
import subprocess
import shlex

import oggi
from oggi.plugins import plant_reference
from ..tools import registry as tools
from ..tools import file_arguments
from ..tools.member_identification import blast

def step(tool, args, inputs=(), outputs=(), stdout=None):
    return dict(tool=tool, args=list(map(str, args)), inputs=list(map(str, inputs)),
                outputs=list(map(str, outputs)), stdout=str(stdout) if stdout else None)


def parse(parser, args):
    def invalid(message):
        raise ValueError(f"{parser.prog}: {message}")
    parser.error = invalid
    parser.allow_abbrev = False
    if any(arg in ("-h", "--help") for arg in args):
        invalid("use /help TOOL to inspect usage")
    return parser.parse_args(args)


def validate(steps):
    if not isinstance(steps, list) or not steps:
        raise ValueError("A plan needs at least one step.")
    result = []
    for raw in steps:
        if not isinstance(raw, dict) or set(raw) - {"tool", "args", "inputs", "outputs", "stdout", "tbtools"}:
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
            if tool in ("reduce", "mcscanx") and "--fast" not in raw["args"] and "--reduce-rs" not in raw["args"]:
                from oggi.preprocessing.reduce import prefer_native_preprocessing
                if prefer_native_preprocessing():
                    raw = {**raw, "args": [*raw["args"], "--fast"]}
            args = parse(oggi.command_parser(tool), raw["args"])
            file_arguments.native(tool, args, inputs, outputs)
            if tool == "mcp" and args.operation == "serve":
                raise ValueError("Start the MCP server from its host client, outside an analysis workflow.")
            if tool == plant_reference.COMMAND:
                plant_reference.validate_options(args)
                if args.species:
                    outputs.extend(str(Path(args.output) / name) for name in plant_reference.OUTPUTS)
                    if args.reference:
                        outputs.append(str(Path(args.output) / "reference.faa"))
            elif tool in ("fasta-stats", "fasta-select", "table-join", "excel-to-tab", "batch-sub"):
                inputs.append(args.input)
                if tool == "fasta-select":
                    inputs.append(args.ids)
                elif tool == "table-join":
                    inputs.append(args.right)
                elif tool == "batch-sub":
                    inputs.append(args.rules)
                outputs.append(args.output)
            elif tool == "reduce":
                inputs.extend([args.gff_dir, args.genome_dir])
                outputs.append(str(Path(args.output) / "assembly_manifest.tsv"))
            elif tool == "identify":
                inputs.extend([args.manifest, *args.hmm.split(","), *(args.ref.split(",") if args.ref else [])])
                outputs.extend(str(Path(args.output) / name) for name in ("gene_to_assembly.tsv", "gene_family.fa", "locus_evidence.tsv", "reference_support.json"))
            elif tool == "subcoli":
                inputs.extend([args.manifest, args.id_table])
                if args.blast:
                    inputs.append(args.blast)
                outputs.extend(args.output + suffix for suffix in (".collinear_pairs.tsv", ".known_pairs.collinearity.tsv"))
            elif tool == "cluster":
                inputs.extend([args.input, args.gene_map])
                inputs.extend(path for path in (args.tree, args.collinear_pairs) if path)
                outputs.append(str(Path(args.output) / "selection.json"))
        else:
            file_arguments.external(tool, raw["args"], inputs, outputs)
        if tool in blast.SEARCH_COMMANDS:
            blast.bind_files(tool, raw["args"], inputs, outputs)
        result.append(step(tool, raw["args"], list(dict.fromkeys(p.replace(os.sep, "/") for p in inputs)),
                           list(dict.fromkeys(p.replace(os.sep, "/") for p in outputs)), dest))
        if "tbtools" in raw:
            from oggi.plugins.tbtools_map import step_origin
            result[-1]["tbtools"] = step_origin(tool, raw["tbtools"])
    return result


def display(s):
    prefix = [] if s["tool"] in tools.EXTERNAL else ["oggi"]
    join = subprocess.list2cmdline if os.name == "nt" else shlex.join
    cmd = join([*prefix, s["tool"], *s["args"]])
    return cmd + (" > " + join([s["stdout"]]) if s["stdout"] else "")

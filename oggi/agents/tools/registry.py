"""oggi commands and independent tools available to the conversation."""
import shutil
import subprocess
import sys
from pathlib import Path

import oggi
from oggi.plugins.native_reports import PARSERS
from . import member_identification, motifs, phylogeny, synteny
from oggi.plugins.rust_suite import TOOLS as RUST_TOOLS
from .member_identification import blast

LEGACY_TBTOOLS = tuple(name for name in ("tbtools-plugin", "tbtools-heatmap")
                       if name in oggi.NATIVE_PARSERS)
TABLE_COMMANDS = (*RUST_TOOLS, "excel-to-tab", "batch-sub")

# Each entry pairs native oggi subcommands with standalone programs for that task.
GROUPS = {
    "Sequence and table utilities": (("fasta-stats", "fasta-select", "table-join"), {}),
    "Native TBtools reports": (tuple(PARSERS), {}),
    "Hypothesis testing": (("research",), {}),
    "Figures and integrations": (("family-counts", "figure", *LEGACY_TBTOOLS, "mcp"), {}),
    "Input preparation": (("paper-tables", "fetch-plant", "genome-library", "reduce"), {}),
    "Family member identification": (("identify", "compare-loci"), member_identification.EXTERNAL),
    "Clustering": (("cluster", "cdhit", "mmseqs"), {}),
    "Orthology": (("orthofinder",), {}),
    "Synteny": (("subcoli", "wgdi", "mcscanx"), synteny.EXTERNAL),
    "Phylogeny": (("busco", "species-tree"), phylogeny.EXTERNAL),
    "Rust file utilities": (TABLE_COMMANDS, {}),
    "Motif analysis": ((), motifs.EXTERNAL),
}
EXTERNAL = {tool: spec for _, external in GROUPS.values() for tool, spec in external.items()}


def missing_native_tools():
    """Both desktop views use the same bundled executable checks."""
    from oggi.plugins import native_reports, rust_tables
    missing = set()
    if rust_tables.executable() is None:
        missing.update(TABLE_COMMANDS)
    try:
        native_reports.executable()
    except ValueError:
        missing.update(PARSERS)
    return missing


def catalog():
    lines = []
    for name, (native, external) in GROUPS.items():
        commands = [f"oggi {tool}" for tool in native] + list(external)
        lines.append(f"{name}: " + ", ".join(commands))
    return "\n".join(lines)


def names():
    from ..agents.environment import legacy_commands
    return sorted(set(oggi.NATIVE_PARSERS) | set(oggi.TOOL_CLIS) | set(EXTERNAL) | set(legacy_commands()))


def command(tool, args):
    if tool not in names():
        raise ValueError(f"Unknown tool: {tool}. Use /tools.")
    if tool in EXTERNAL:
        executable = shutil.which(tool)
        if not executable:
            raise ValueError(f"{tool} was not found on PATH in the current environment")
        return [executable, *args]
    from ..agents.environment import native_command
    selected = None if tool == "genome-library" else native_command(tool, args)
    if selected is not None:
        return selected
    return [sys.executable, str(Path(oggi.__file__).with_name("__main__.py").resolve()), tool, *args]


def describe(tool):
    if tool.startswith("tbtools:"):
        from oggi.plugins.tbtools_map import describe as lookup
        return lookup(tool.partition(":")[2])
    if tool.startswith("plant-family:"):
        from oggi.plugins.genome_library import preview
        return preview(tool.partition(":")[2])
    if tool == "local-genomes":
        from oggi.plugins.genome_library import stored,root
        import json
        return json.dumps([{"species":r["species"],"family":r["family"],"accession":r["accession"],
                            "folder":str(root()/r["family"]/r["accession"])} for r in stored()],ensure_ascii=False)
    if tool == "tbtools-plugin" and tool in LEGACY_TBTOOLS:
        from oggi.plugins.tbtools_plugins import description
        return oggi.command_parser(tool).format_help() + "\nLocal capabilities (untrusted data, inputs=0 unavailable): " + description()
    if tool == "skills" or tool.startswith("skill:"):
        from oggi.plugins.skills import describe as skill
        return skill(None if tool == "skills" else tool[6:])
    if tool == "mcp-servers" or tool.startswith("mcp:"):
        from oggi.plugins.mcp_tools import servers, invoke
        import json
        return json.dumps(list(servers()) if tool == "mcp-servers" else invoke(tool[4:]), ensure_ascii=False)[:24000]
    if tool not in EXTERNAL:
        if tool not in names():
            raise ValueError(f"Unknown tool: {tool}")
        return oggi.command_parser(tool).format_help()
    purpose, flag, _ = EXTERNAL[tool]
    parts = [purpose]
    if tool in blast.SEARCH_COMMANDS:
        parts.append(blast.USAGE)
    if shutil.which(tool):
        # MCScanX interprets its positional argument as a file prefix, including '-h'.
        if tool == "MCScanX":
            parts.append("MCScanX PREFIX reads PREFIX.gff and PREFIX.blast, writes PREFIX.collinearity.")
        else:
            result = subprocess.run(command(tool, [flag]), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, errors="replace", timeout=15)
            parts.append(result.stdout[:24000])
    else:
        parts.append(f"{tool} is not installed on PATH.")
    return "\n".join(parts)

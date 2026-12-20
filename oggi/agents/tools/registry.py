"""oggi commands and independent tools available to the conversation."""
import shutil
import subprocess
import sys
from pathlib import Path

import oggi
from . import member_identification, motifs, phylogeny, synteny
from .member_identification import blast

# Each entry pairs native oggi subcommands with standalone programs for that task.
GROUPS = {
    "Hypothesis testing": (("research",), {}),
    "Figures and integrations": (("family-counts", "figure", "tbtools-heatmap", "mcp"), {}),
    "Input preparation": (("paper-tables", "fetch-plant", "reduce"), {}),
    "Family member identification": (("identify", "compare-loci"), member_identification.EXTERNAL),
    "Clustering": (("cluster", "cdhit", "mmseqs"), {}),
    "Orthology": (("orthofinder",), {}),
    "Synteny": (("subcoli", "wgdi", "mcscanx"), synteny.EXTERNAL),
    "Phylogeny": (("busco", "species-tree"), phylogeny.EXTERNAL),
    "Motif analysis": ((), motifs.EXTERNAL),
}
EXTERNAL = {tool: spec for _, external in GROUPS.values() for tool, spec in external.items()}


def catalog():
    lines = []
    for name, (native, external) in GROUPS.items():
        commands = [f"oggi {tool}" for tool in native] + list(external)
        lines.append(f"{name}: " + ", ".join(commands))
    return "\n".join(lines)


def names():
    return sorted(set(oggi.NATIVE_PARSERS) | set(oggi.TOOL_CLIS) | set(EXTERNAL))


def command(tool, args):
    if tool not in names():
        raise ValueError(f"Unknown tool: {tool}. Use /tools.")
    if tool in EXTERNAL:
        executable = shutil.which(tool)
        if not executable:
            raise ValueError(f"{tool} was not found on PATH in the current environment")
        return [executable, *args]
    return [sys.executable, str(Path(oggi.__file__).with_name("__main__.py").resolve()), tool, *args]


def describe(tool):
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

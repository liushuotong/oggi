"""OGGI commands and independent tools available to the conversation."""
import shutil
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

import oggi


# task, help switch, GFA method contract (optional)
EXTERNAL = {
    "makeblastdb": ("Build a protein or nucleotide BLAST database", "-help", None),
    "blastp": ("Search protein queries against a protein database or subject", "-help", None),
    "blastn": ("Search nucleotide queries against nucleotide sequences", "-help", None),
    "blastx": ("Search translated nucleotide queries against proteins", "-help", None),
    "tblastn": ("Search protein queries against translated nucleotide sequences", "-help", None),
    "diamond": ("Fast protein homology search and database construction", "help", "diamond"),
    "hmmsearch": ("Search proteins with a profile HMM", "-h", "hmmer"),
    "hmmscan": ("Scan proteins against a profile HMM database", "-h", "hmmer"),
    "hmmbuild": ("Build a profile HMM from an alignment", "-h", "hmmer"),
    "hmmpress": ("Prepare a profile HMM database for hmmscan", "-h", "hmmer"),
    "mafft": ("Align family protein sequences; alignment goes to stdout", "--help", "mafft"),
    "trimal": ("Trim an existing multiple alignment", "-h", None),
    "iqtree": ("Infer a gene tree from an alignment", "-h", "iqtree-fasttree"),
    "FastTree": ("Infer an approximate gene tree; tree goes to stdout", "-help", "iqtree-fasttree"),
    "meme": ("Discover motifs in family sequences", "-h", "meme"),
    "MCScanX": ("Infer collinear blocks from prepared native inputs", "-h", "mcscanx"),
}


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
    if tool not in EXTERNAL:
        if tool not in names():
            raise ValueError(f"Unknown tool: {tool}")
        return oggi.command_parser(tool).format_help()
    purpose, flag, skill = EXTERNAL[tool]
    parts = [purpose]
    if skill:
        # Expose the biological method, not legacy GFA wrapper names or output promises.
        text = files("oggi_agents").joinpath("skills", skill + ".md").read_text()
        parts += [line for line in text.splitlines() if line.startswith(("analysis_goal:", "command_builder:"))]
    if tool in {"blastp", "blastn", "blastx", "tblastn"}:
        parts.append("Use -query with -subject for a single FASTA, or -db for a formatted database. "
                     "Use -outfmt 6 for tabular hits. No hits is a valid result.")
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

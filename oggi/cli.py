"""oggi command registry and dispatch shared by the CLI and terminal agent."""
import argparse
import importlib
import importlib.util
import sys

from . import __version__
from .plugins import native_reports, utilities, genome_library
from .plugins import family_counts, figures, mcp_tools, paper_tables, plant_reference
from .plugins import rust_suite, rust_tables
from .family.command import add_identify_parser
from .preprocessing import add_reduce_parser
from .synteny.command import add_mcscanx_parser, add_subcoli_parser

# pass-through subcommands: (module, entry function); all remaining
# arguments are handed to that module's own argparse
TOOL_CLIS = {
    "busco": ("oggi.phylogeny.busco", "run_busco_cli"),
    "species-tree": ("oggi.phylogeny.species_tree", "run_species_tree_cli"),
    "cdhit": ("oggi.clustering.cdhit", "run_cdhit"),
    "mmseqs": ("oggi.clustering.mmseqs", "run_mmseqs_cli"),
    "orthofinder": ("oggi.orthology.orthofinder", "run_orthofinder_cli"),
    "wgdi": ("oggi.synteny.wgdi", "run_wgdi_cli"),
}


def add_cluster_parser(sp):
    from .clustering.cli import add_parser
    return add_parser(sp)


# Shared by the native CLI and the agent planner so they validate identical options.
def add_research_parser(sub):
    from .agents.research.command import add_parser
    return add_parser(sub)


NATIVE_PARSERS = {
    **native_reports.PARSERS,
    "fasta-stats": utilities.add_stats,
    "fasta-select": utilities.add_select,
    "table-join": utilities.add_join,
    "excel-to-tab": rust_tables.add_excel,
    "batch-sub": rust_tables.add_batch,
    "research": add_research_parser,
    "paper-tables": paper_tables.add_tables,
    "compare-loci": paper_tables.add_compare,
    "figure": figures.add_parser,
    "family-counts": family_counts.add_parser,
    "genome-library": genome_library.add_parser,
    "mcp": mcp_tools.add_parser,
    plant_reference.COMMAND: plant_reference.add_parser,
    "reduce": add_reduce_parser,
    "identify": add_identify_parser,
    "subcoli": add_subcoli_parser,
    "cluster": add_cluster_parser,
    **{name: rust_suite.parser(name) for name in rust_suite.TOOLS},
    "mcscanx": add_mcscanx_parser,
}


# Shared argument schemas. The desktop can validate a separately installed
# Conda adapter without shipping its Java host or RPC implementation.
def plugin_parser(sp):
    p = sp.add_parser("tbtools-plugin", help="Run a local TBtools plugin without a window")
    p.add_argument("--plugin", required=True, help="Exact installed name or TableTools operation")
    p.add_argument("--input", required=True, action="append", help="Workspace file, repeat in argument order")
    p.add_argument("-o", "--output", required=True, help="New workspace output file")
    return p


def heatmap_parser(sp):
    parser = sp.add_parser("tbtools-heatmap", help="render a labeled tab-delimited matrix using local TBtools-II")
    parser.add_argument("--matrix", required=True)
    parser.add_argument("-o", "--output", help="default: MATRIX_STEM.tbtools-heatmap.pdf; PNG and SVG are also supported")
    return parser


LEGACY_SCHEMAS = {"tbtools-plugin": plugin_parser, "tbtools-heatmap": heatmap_parser}


# Only standalone distributions with the legacy adapters expose these commands.
if importlib.util.find_spec("oggi.plugins.tbtools_plugins") is not None:
    from .plugins import tbtools_plugins, tbtools
    NATIVE_PARSERS["tbtools-plugin"] = tbtools_plugins.add_parser
    NATIVE_PARSERS["tbtools-heatmap"] = tbtools.add_parser


def command_parser(command):
    if command in TOOL_CLIS:
        parser = importlib.import_module(TOOL_CLIS[command][0]).build_parser()
    elif command not in NATIVE_PARSERS and command in LEGACY_SCHEMAS:
        from .agents.agents.environment import legacy_commands
        if command not in legacy_commands():
            raise KeyError(command)
        parser = LEGACY_SCHEMAS[command](argparse.ArgumentParser().add_subparsers())
    else:
        parser = NATIVE_PARSERS[command](argparse.ArgumentParser().add_subparsers())
    parser.prog = "oggi " + command
    return parser


def main():
    argv = sys.argv[1:]
    if argv[:2] == ["research", "cycle"]:
        # Operator entry point. Never expose recursive studies as workflow steps.
        from .agents.entrypoints.study import main as study
        return study(argv[2:])
    if argv[:1] == ["tools"]:
        import json
        from .agents.tools import categories, registry
        tools = argparse.ArgumentParser(prog="oggi tools", description="List available analysis commands by category.")
        tools.add_argument("--json", action="store_true", help="Print the bilingual command catalog")
        opts = tools.parse_args(argv[1:])
        print(json.dumps(categories.catalog(), ensure_ascii=False) if opts.json else registry.catalog())
        return
    if argv and argv[0] == "gui":
        from pathlib import Path
        from subprocess import CalledProcessError
        from .agents.agents.link import open_gui
        gui = argparse.ArgumentParser(prog="oggi gui", description="Open this workspace in the desktop app.")
        gui.add_argument("--workspace", type=Path, default=Path.cwd())
        args = gui.parse_args(argv[1:])
        try:
            open_gui(args.workspace)
        except (OSError, ValueError, CalledProcessError) as exc:
            gui.exit(2, f"oggi gui: {exc}\n")
        return
    if argv and argv[0] in (*NATIVE_PARSERS, *TOOL_CLIS) and not any(arg in ("-h", "--help") for arg in argv):
        from .agents.agents.link import observe
        with observe(argv[0]):
            return _dispatch(argv)
    return _dispatch(argv)


def _dispatch(argv):
    if argv and argv[0] == "agents":
        from .agents.entrypoints.tui import main as agents_main
        raise SystemExit(agents_main(argv[1:]))
    if argv and argv[0] in TOOL_CLIS:      # tool modules have their own CLI
        mod_name, func_name = TOOL_CLIS[argv[0]]
        mod = importlib.import_module(mod_name)
        sys.argv = [sys.argv[0] + " " + argv[0]] + argv[1:]
        getattr(mod, func_name)()
        return

    parser = argparse.ArgumentParser(
        prog="oggi",
        description="oggi pangenome pipeline: reduce -> identify -> subcoli -> cluster\n"
                    "BUSCO phylogeny: busco -> species-tree\n"
                    "tool wrappers (own CLI): cdhit | mmseqs | orthofinder | wgdi | mcscanx",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--version", action="version",
                        version="oggi " + __version__)
    sp = parser.add_subparsers(dest="module", metavar="<module>")

    for build in NATIVE_PARSERS.values():
        build(sp)
    from .plugins import tbtools_map
    tbtools_map.add_parser(sp)
    sp.add_parser("tools", help="list analysis commands and standalone tools")
    sp.add_parser("gui", help="open this workspace in the desktop app")
    sp.add_parser("agents", help="open the oggi agents terminal workbench")

    if len(argv) == 0:
        parser.print_help()
        sys.exit(0)
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        sys.exit(1)
    if args.module == "reduce" and not args.fast_mode and not args.reduce_rs:
        from .preprocessing.reduce import prefer_native_preprocessing
        args.fast_mode = prefer_native_preprocessing()
    result = args.func(args)
    if args.module == 'cluster' and isinstance(result, dict) and result.get('status') == 'failed':
        sys.exit(2)

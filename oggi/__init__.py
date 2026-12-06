"""orthologous-gene-group integrative analysis toolkit."""
from ._version import __version__

# Keep the public functions originally exposed by the oggi module.
from .cli import NATIVE_PARSERS, TOOL_CLIS, add_cluster_parser, command_parser, main
from .family.command import add_identify_parser, run_identify
from .inputs import load_manifest
from .preprocessing import (
    GFF_EXTS, PROTEIN_EXTS, REDUCE_RS_BINARIES, REDUCE_RS_ENV,
    add_reduce_parser, find_reduce_rs_engine, require_reduce_rs_engine, run_reduce,
)
from .synteny.command import add_mcscanx_parser, add_subcoli_parser, run_mcscanx, run_subcoli

"""One-file native reports. No Java lookup, shell or on-demand builds."""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .utilities import _output


@dataclass(frozen=True)
class Report:
    name: str
    label: str
    zh: str
    summary: str
    summary_zh: str
    source: str
    result: str
    category: str
    reference: str
    licence: str = "BSD-2-Clause"
    dependencies: tuple[str, ...] = ()
    parameters: tuple[str, ...] = ("--input", "--output")


REPORTS = (
    Report(
        "matrix-heatmap",
        "Matrix heatmap",
        "矩阵热图",
        "Render a labeled numeric matrix, with blank cells or NA shown in gray.",
        "绘制数值矩阵，空值和 NA 显示为灰色。",
        "Labeled TSV",
        "New SVG, PNG or PDF",
        "Bridge",
        "TBtools-II RPC version unverified",
        dependencies=("System fonts for raster output",),
        parameters=("--input", "--output", "--title"),
    ),
    Report(
        "table-cast",
        "TableTools.castLongToWide",
        "长表转宽表",
        "Cast three columns in first-seen order. Reject duplicate cells and leave absent values empty.",
        "按首次出现的顺序还原宽表。无表头时用 --no-header。",
        "Three-column TSV with a header unless --no-header is set",
        "TSV",
        "Bridge",
        "TBtools-II 2.550 (see GUIDE for differences)",
        parameters=("--input", "--output", "--no-header"),
    ),
    Report(
        "table-melt",
        "TableTools.melt",
        "宽表转长表",
        "Melt a wide TSV in row order. Preserve empty values and require unique row and column keys.",
        "保留首列标识并按行展开。",
        "Wide TSV",
        "TSV (ID, variable, value)",
        "Bridge",
        "TBtools-II 2.550 (see GUIDE for differences)",
    ),
    Report(
        "table-transpose",
        "TableTools.transpose",
        "表格转置",
        "Transpose a rectangular TSV, including the first row. Reject ragged input.",
        "交换表格行列。",
        "TSV",
        "TSV",
        "Bridge",
        "TBtools-II 2.550 (see GUIDE for differences)",
    ),
    Report(
        "plant-go-slim",
        "Plant GO Slim",
        "植物 GO Slim 汇总",
        "Count direct GO identifiers per record, without parent propagation. Retain unmatched IDs as not_in_slim.",
        "汇总已有注释中直接匹配的条目。",
        "ID and annotations (TSV)",
        "TSV",
        "Add-on",
        "oggi ReportCore 29833ec",
        "BSD-2-Clause / GO slim CC BY 4.0",
    ),
    Report(
        "kegg-ko-counts",
        "KEGG KO Counts",
        "KO 计数",
        "Count distinct first-column IDs per KO in subsequent columns. Repeated annotations count once.",
        "按 KO 汇总已有注释。",
        "ID and annotations (TSV)",
        "TSV",
        "Add-on",
        "oggi ReportCore 29833ec",
    ),
    Report(
        "busco-review",
        "BUSCO Review",
        "BUSCO 报告汇总",
        "Count unique markers by status. Ignore unrecognized statuses and reject conflicting states.",
        "按状态汇总已有报告。",
        "BUSCO full_table.tsv",
        "TSV",
        "Add-on",
        "oggi ReportCore 29833ec",
    ),
)


def executable():
    name = "oggi-tbtools.exe" if os.name == "nt" else "oggi-tbtools"
    root = Path(__file__).resolve().parents[2]
    override = os.environ.get("OGGI_TBTOOLS_BIN")
    paths = (
        [Path(override)]
        if override
        else [
            root / "bin" / name,
            root / "tbtools_rs/target/release" / name,
            Path(sys.executable).parent / name,
        ]
    )
    if not override and (found := shutil.which(name)):
        paths.append(Path(found))
    for path in paths:
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return path
    raise ValueError(f"Missing {name}. Set OGGI_TBTOOLS_BIN to its absolute path.")


def check_output(name, dest):
    if ".." in dest.parts or any(p.is_symlink() for p in dest.parents):
        raise ValueError("Unsafe output path")
    if name == "matrix-heatmap" and dest.suffix.lower() not in (".svg", ".png", ".pdf"):
        raise ValueError("Expected SVG, PNG or PDF output")


def run(report, args):
    try:
        source, dest = Path(args.input), Path(args.output)
        if not source.is_file():
            raise ValueError("A regular input file is required")
        check_output(report.name, dest)
        options = []
        if report.name == "matrix-heatmap":
            fmt = dest.suffix.lower().lstrip(".")
            options = [fmt, args.title]
        elif report.name == "table-cast" and args.no_header:
            options = ["--no-header"]
        binary = executable()
        with source.open("rb") as data, _output(dest) as output:
            result = subprocess.run(
                [str(binary), report.name, *options],
                stdin=data,
                stdout=output,
                stderr=subprocess.PIPE,
                check=False,
            )
            if result.returncode:
                raise ValueError(
                    result.stderr.decode("utf-8", "replace").strip()
                    or "Native report failed"
                )
    except (OSError, ValueError) as exc:
        raise SystemExit(f"{report.name}: {exc}") from exc


def add_parser(report, sub):
    parser = sub.add_parser(
        report.name, help=report.summary, description=report.summary
    )
    parser.add_argument("--input", required=True, help=report.source)
    parser.add_argument("-o", "--output", required=True, help=report.result)
    if "--title" in report.parameters:
        parser.add_argument("--title", default="", help="Optional figure title")
    if "--no-header" in report.parameters:
        parser.add_argument("--no-header", action="store_true",
                            help="Treat the first row as data, as in TBtools-II melt output")
    parser.set_defaults(func=partial(run, report))
    return parser


PARSERS = {r.name: partial(add_parser, r) for r in REPORTS}

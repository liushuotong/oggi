"""Shared CLI, desktop and plan contracts for file-oriented Rust utilities."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .rust_tables import backend
from .utilities import _output


def field(key, zh, en, default=None, *, choices=(), kind="text"):
    return {
        "key": key,
        "zh": zh,
        "en": en,
        "default": default,
        "choices": list(choices),
        "kind": kind,
    }


def flag(key, zh, en):
    return field(key, zh, en, False, kind="bool")


def tool(zh, en, desc, help_text, source, output, *fields):
    return {
        "zh": zh,
        "en": en,
        "purpose_zh": desc,
        "purpose_en": help_text,
        "input_zh": source,
        "input_en": source,
        "output_zh": output,
        "output_en": output,
        "kind": "command",
        "fields": [
            field("input", "输入文件", "Input file", kind="file"),
            *fields,
            field("output", "新文件路径", "New output path"),
        ],
    }


title = field("title", "图标题（可选）", "Title (optional)", "")
label = field("label", "标签列", "Label column", "label")
value = field("value", "数值列", "Value column", "value")
size = field("size", "气泡面积列", "Area column", "count")
prob = field("prob", "显著性列", "P-value column", "p")
order = field("order", "排序方向", "Order", "desc", choices=("desc", "asc"))
TOOLS = {
    "go-bubble": tool(
        "富集气泡图",
        "Enrichment bubble plot",
        "用横坐标、面积和颜色表示数值、数量和显著性。",
        "Map values to position, counts to area and p-values to color.",
        "TSV (label, value, count, p)",
        "SVG",
        label,
        value,
        size,
        prob,
        title,
    ),
    "batch-bubble": tool(
        "分组批量气泡图",
        "Batch bubble plots",
        "按分组列分别绘图，导出带索引的压缩包。",
        "Split one table by group into indexed SVG files.",
        "TSV (group, label, value, count, p)",
        "ZIP (SVG + index.tsv)",
        field("group", "分组列", "Group column", "group"),
        label,
        value,
        size,
        prob,
        title,
        flag(
            "shared-scale",
            "所有分组共用横轴范围与气泡面积比例",
            "Share x-axis limits and bubble area scale across all groups",
        ),
    ),
    "barplot": tool(
        "柱状图",
        "Bar plot",
        "绘制有正负基线的横向柱状图。",
        "Draw signed horizontal bars in input order.",
        "TSV (label, value)",
        "SVG",
        label,
        value,
        title,
    ),
    "fasta-revcomp": tool(
        "反向互补",
        "Reverse complement",
        "保留标题、大小写和记录顺序，支持 IUPAC 简并字符。",
        "Keep FASTA headers, case and order. Accept IUPAC symbols.",
        "FASTA",
        "FASTA",
        field("alphabet", "字母表", "Alphabet", "dna", choices=("dna", "rna")),
        field("threads", "线程数", "Threads", 2, kind="int"),
    ),
    "sequence-sort": tool(
        "序列多条件排序",
        "Sort sequences",
        "按长度、GC 比例或标识符稳定排序。",
        "Stable sort by length, GC fraction or first header token.",
        "FASTA",
        "FASTA",
        field("by", "排序字段", "Sort by", "length", choices=("length", "gc", "id")),
        order,
    ),
    "fastq-to-fasta": tool(
        "FASTQ 转 FASTA",
        "FASTQ to FASTA",
        "检查质量字符长度，保留完整标题。",
        "Check quality lengths and retain full headers.",
        "FASTQ",
        "FASTA",
    ),
    "fasta-sort-length": tool(
        "FASTA 长度排序",
        "Sort FASTA by length",
        "等长记录保留原始次序。",
        "Keep original order for equal lengths.",
        "FASTA",
        "FASTA",
        order,
    ),
    "cytoscape-export": tool(
        "Cytoscape 网络表",
        "Cytoscape network tables",
        "从相关矩阵和 P 值矩阵导出节点及无向边。",
        "Export unique undirected edges and all nodes from matched symmetric matrices.",
        "TSV (r) + TSV (p)",
        "ZIP (nodes.tsv + edges.tsv)",
        field("pvalues", "P 值矩阵", "P-value matrix", kind="file"),
        field(
            "min-abs",
            "最小绝对相关系数",
            "Minimum absolute correlation",
            0.0,
            kind="float",
        ),
        field("max-p", "最大 P 值", "Maximum p-value", 1.0, kind="float"),
    ),
    "newick-tips": tool(
        "按树序导出叶标签",
        "List Newick tips",
        "按文件中的叶节点次序输出，保留重复项。",
        "List tip labels in file order, including duplicates.",
        "Newick",
        "TSV (order, label)",
    ),
    "random-select": tool(
        "随机抽选",
        "Random selection",
        "每行一项，默认不放回，可指定种子和去重。",
        "Sample nonempty lines. Preserve duplicates unless deduplication is selected.",
        "UTF-8 TXT",
        "UTF-8 TXT",
        field("count", "抽选数量", "Sample size", 1, kind="int"),
        field("seed", "种子（可选）", "Seed (optional)", ""),
        field("unique", "先去重", "Deduplicate", False, kind="bool"),
        field("replace", "放回抽样", "With replacement", False, kind="bool"),
    ),
    "qr-code": tool(
        "生成二维码",
        "Generate QR code",
        "将文本文件编码为二维码，忽略末尾一个换行。",
        "Encode UTF-8 text, dropping one final newline. Output type follows the extension.",
        "UTF-8 TXT",
        "PNG / SVG",
        field("scale", "每模块像素", "Pixels per module", 8, kind="int"),
        field("ecc", "纠错级别", "Error correction", "M", choices=("L", "M", "Q", "H")),
    ),
}


# Keep group membership explicit so desktop and CLI use exactly the same fields.
WAVE2 = tuple(TOOLS)
regions = field("regions", "区间文件", "Regions BED", kind="file")
matrix = "TSV (id + numeric columns)"


DIAMOND_FIELDS = (
    flag("diamond", "从蛋白 FASTA 运行 DIAMOND", "Run DIAMOND on protein FASTA"),
    field("threads", "DIAMOND 线程数", "DIAMOND threads", 1, kind="int"),
)


STATISTICS = {
    "qpcr-summary": tool(
        "qPCR 结果分组汇总",
        "Grouped qPCR results",
        "只汇总已计算的数值，按组和指标统计有效数、缺失数、均值、样本标准差和中位数。",
        "Summarize existing values by group and metric. Blanks and NA are missing. No normalization.",
        "TSV / CSV / XLSX (long or wide)",
        "TSV / HTML",
        field("sheet", "XLSX 工作表（默认第一张）", "XLSX sheet (default first)", ""),
        field(
            "header-row",
            "表头记录号（从 1 起）",
            "Header record (1-based)",
            1,
            kind="int",
        ),
        field(
            "wide-cols",
            "宽表指标列（用 | 分隔，替代指标和数值列）",
            "Wide columns separated by | (overrides metric and value)",
            "",
        ),
        field(
            "missing-label",
            "额外缺失标记（非数字）",
            "Additional missing label (non-numeric)",
            "",
        ),
        field("group-col", "分组列", "Group column", "group"),
        field("metric-col", "指标列", "Metric column", "metric"),
        field("value-col", "数值列", "Value column", "value"),
        flag(
            "interactive", "交互查询汇总结果（HTML）", "Explore grouped results (HTML)"
        ),
    ),
    "sample-distance": tool(
        "样本距离热图",
        "Sample distance",
        "每行一个样本，计算欧氏距离矩阵并绘制热图。",
        "Euclidean distances between rows. No scaling or clustering.",
        matrix,
        "ZIP (distance.tsv, heatmap.svg)",
    ),
    "pan-core-table": tool(
        "泛核心统计",
        "Pan and core expectations",
        "行是条目，列是样本。按均匀无放回子集计算期望。",
        "Expected union, intersection and difference by sample size. Nonnegative counts.",
        matrix,
        "TSV / ZIP (repeats > 0)",
        field(
            "repeats",
            "抽样次数（正数输出 ZIP）",
            "Permutations (positive requires ZIP)",
            0,
            kind="int",
        ),
        field("seed", "抽样种子", "Seed", "42"),
    ),
    "matrix-pca": tool(
        "主成分分析",
        "Principal components",
        "行是样本，列是变量。居中后做 SVD。",
        "Center variables and compute SVD. Rows are samples.",
        matrix,
        "ZIP (scores, loadings, variance)",
        flag("standardize", "按样本标准差缩放", "Scale by sample SD"),
        flag("pca-report", "附加主成分得分图和各变量的中心与缩放值", "Include PC1/PC2 scores plot and preprocessing table"),
    ),
    "corrplot": tool(
        "相关热图",
        "Correlation plot",
        "每行一个变量。输出 Pearson 相关系数、双侧 P 值和热图。",
        "Row Pearson correlations, two-sided p-values and heatmap.",
        matrix,
        "ZIP (TSV + SVG)",
    ),
    "super-corrplot": tool(
        "相关显著性图",
        "Correlation with significance",
        "Pearson 或 Spearman 相关图与配对表。Spearman 使用近似 P 值。",
        "Pearson or Spearman (approximate p-values) with optional BH adjustment.",
        matrix,
        "ZIP (TSV + SVG + pairs.tsv)",
        field(
            "method", "相关方法", "Method", "pearson", choices=("pearson", "spearman")
        ),
        flag("bh", "按 BH 校正显著性", "Use BH-adjusted significance"),
    ),
    "correlation-matrix": tool(
        "相关与显著性矩阵",
        "Correlation and p-values",
        "每行一个变量，至少三列观测值。",
        "Rows are variables with at least three complete observations.",
        matrix,
        "ZIP (correlation.tsv, pvalues.tsv)",
    ),
}
VISUAL = {
    "bubble-filter": tool(
        "筛选气泡图",
        "Filtered bubbles",
        "按 P 值、数量筛选并排序。交互 HTML 包含筛选前的全部绘图数据。",
        "Filter and rank bubbles. Interactive HTML contains all input plot rows.",
        "TSV (label, value, count, p) / ZIP (bubbles.tsv)",
        "SVG / HTML",
        flag(
            "interactive", "交互筛选（输出 HTML）", "Interactive filters (HTML output)"
        ),
        label,
        value,
        size,
        prob,
        field("max-p", "最大 P 值", "Maximum p-value", 1.0, kind="float"),
        field("limit", "最多显示行数", "Maximum rows", 20, kind="int"),
        title,
        field("min-count", "最小数量", "Minimum count", 0.0, kind="float"),
        field(
            "rank-by", "排序依据", "Rank by", "p", choices=("p", "count", "magnitude")
        ),
    ),
    "genome-dotplot": tool(
        "坐标点阵图",
        "Coordinate dot plot",
        "读取坐标表、lens-compare ZIP 或已有共线报告。提供位置表后，勾选 MCScanX 读取十二列表，或勾选 DIAMOND 从蛋白 FASTA 自动计算区块并绘图。",
        "Plot coordinates, a lens-compare ZIP or a collinearity report. With positions, select MCScanX for hits or DIAMOND for protein FASTA.",
        "TSV (x, y) / ZIP (points.tsv) / (COLLINEARITY / hits / protein FASTA) + positions",
        "SVG / HTML",
        *DIAMOND_FIELDS,
        flag(
            "mcscanx",
            "从十二列相似性表计算区块（需位置表）",
            "Run MCScanX from 12-column hits and positions",
        ),
        field(
            "positions",
            "共线报告位置表（默认 BED4）",
            "Positions for report (default BED4)",
            "",
            kind="file",
        ),
        flag(
            "id-second",
            "旧式位置表（染色体、ID、起点、终点，起点从 1 开始）",
            "Legacy positions (chr, ID, start, end, 1-based inclusive)",
        ),
        flag(
            "interactive", "可拖动标注（输出 HTML）", "Interactive labels (HTML output)"
        ),
        flag("diagonal", "绘制 y=x", "Draw identity line"),
        field("label-col", "标注列（可选）", "Label column (optional)", ""),
        field("x-col", "横坐标列", "X column", "x"),
        field("y-col", "纵坐标列", "Y column", "y"),
    ),
    "sankey-plot": tool(
        "桑基图",
        "Sankey diagram",
        "按起点和终点汇总正权重，默认双列，可选多级。",
        "Aggregate positive flows between two columns.",
        "TSV (source, target, value)",
        "SVG",
        flag("multilevel", "多级无环布局", "Multilevel DAG layout"),
    ),
    "set-overlap": tool(
        "集合交集图",
        "Set intersections",
        "去重后统计互斥交集。两到四组时另附韦恩图。可直接读取含成员的聚类或交集 ZIP。勾选计数矩阵后，可读取多报告家族计数 ZIP，按最低计数划分成员并保留完整计数表，供重新比较。",
        "Exclusive intersections with an UpSet plot and a Venn diagram for two to four sets. Reopen cluster and interactive overlap reports. Apply a minimum count to count matrices and retain the original counts for reclustering.",
        "TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / OGGI membership ZIP",
        "ZIP (TSV + SVG, optional HTML)",
        flag("copy-counts", "计数矩阵（TSV 或计数聚类、交集或多报告家族 ZIP）", "Count matrix (TSV or count cluster/overlap or family report ZIP)"),
        field("min-copies", "每组最低计数（含，计数矩阵模式）", "Minimum count per group (inclusive, count mode)", 1, kind="int"),
        flag(
            "interactive", "附交集查询页和全部成员", "Include explorer and all members"
        ),
    ),
    "manhattan-plot": tool(
        "矩形曼哈顿图",
        "Manhattan plot",
        "按首次出现的分组顺序绘制位置和负对数 P 值。",
        "Plot positions and −log10(p) in first-seen chromosome order.",
        "TSV (chrom, position, p)",
        "SVG / HTML",
        flag(
            "interactive", "可拖动标注（输出 HTML）", "Interactive labels (HTML output)"
        ),
        field(
            "threshold",
            "P 值参考线（0 关闭）",
            "P threshold (0 disables)",
            0.0,
            kind="float",
        ),
        field("label-col", "标注列（可选）", "Label column (optional)", ""),
    ),
    "pdf-words": tool(
        "PDF 词频",
        "PDF word frequencies",
        "按 Unicode 词界汇总 PDF 或 ZIP 内所有 PDF 的文本词频，不含 OCR。",
        "Count Unicode words across a text PDF or ZIP of PDFs. No OCR.",
        "PDF / ZIP",
        "TSV (word, count)",
    ),
}
FILES = {
    "annotation-diff": tool(
        "注释版本差异",
        "Annotation changes",
        "比较两版 GFF3 的基因与转录本结构，汇总边界、父级和外显子归属变化，可另列重叠候选。",
        "Compare GFF3 genes and optional transcript structures by unique ID. Original first.",
        "GFF3 + GFF3",
        "ZIP (changes.tsv, summary.tsv)",
        field("revised", "修订版", "Revised GFF3", kind="file"),
        flag("exons", "比较外显子坐标集合", "Compare exon coordinates by gene"),
        flag(
            "transcripts",
            "逐转录本比较（含外显子与父级）",
            "Compare transcripts including exons and parent IDs",
        ),
        flag(
            "overlaps",
            "列出增删 ID 的同向重叠候选",
            "Report same-strand overlaps of removed and added IDs",
        ),
        flag("details", "按字段列出差异", "Include field-level changes"),
    ),
    "wgdi-export": tool(
        "WGDI 格式导出",
        "WGDI input export",
        "从 GFF3 的 gene 和长度表导出 WGDI 的 gff 和 lens，默认保留原 ID。",
        "Export WGDI gff and lens from gene rows and chromosome lengths. Preserve IDs.",
        "GFF3 + TSV (chrom, length)",
        "ZIP (genes.gff, genome.lens)",
        field("lengths", "长度表", "Lengths TSV", kind="file"),
        field(
            "prefix",
            "新编号前缀（留空保留 ID）",
            "New ID prefix (blank preserves IDs)",
            "",
        ),
    ),
    "split-records": tool(
        "分段并映射注释",
        "Split records and remap GTF",
        "按指定长度切分 FASTA，并重映射 GTF。跨界特征或同一基因分散到多段时停止。",
        "Split at fixed widths, remap GTF and reject split features or genes.",
        "FASTA + GTF",
        "ZIP (parts.fa, parts.gtf, map.tsv)",
        field("annotations", "注释文件", "GTF", kind="file"),
        field("width", "每段长度", "Part length", kind="int"),
        flag("avoid-genes", "断点前移避开基因", "Move cuts left to avoid genes"),
    ),
    "genome-summary": tool(
        "组装长度汇总",
        "Assembly summary",
        "汇总长度及组成，可按块读取 FASTA，报告长度过滤、连续 N、Nx 和 NGx。",
        "Length and composition statistics, with optional streaming Nx, NGx and gap reports.",
        "FASTA / FASTA.GZ",
        "TSV / ZIP",
        flag(
            "report", "完整统计报告（ZIP，含扩展与分布）", "Full streaming report (ZIP)"
        ),
        field(
            "minimum-length",
            "报告最短记录长度",
            "Minimum record length for report",
            1,
            kind="int",
        ),
        field(
            "gap-size", "报告连续 N 最短长度", "Minimum N run in report", 10, kind="int"
        ),
        field(
            "reference-size",
            "报告参考长度（0 为不指定）",
            "Reference length for report (0 disables)",
            0,
            kind="int",
        ),
        flag("extended", "增列 N90、L90、auN", "Include N90, L90 and auN"),
        flag(
            "distribution",
            "导出长度分布和逐条统计（ZIP）",
            "Length distribution and records (ZIP)",
        ),
    ),
    "fasta-summary": tool(
        "FASTA 逐条统计",
        "FASTA summary",
        "移除星号，输出逐条及全文件统计。",
        "Per-record and combined statistics, ignoring asterisks.",
        "FASTA",
        "ZIP (records.tsv, summary.tsv)",
        field("kind", "类型", "Type", "dna", choices=("dna", "protein")),
    ),
    "protein-summary": tool(
        "蛋白基础统计",
        "Protein summary",
        "批量统计长度、平均分子质量和 GRAVY，可增列单同位素质量、理论等电点、电荷及消光系数等。",
        "Batch length, average mass and GRAVY with optional mass, pI, charge and optical properties.",
        "FASTA",
        "TSV",
        flag(
            "composition",
            "增列残基计数和百分比",
            "Include residue counts and percentages",
        ),
        flag(
            "diversity",
            "增列种类数和组成熵",
            "Include richness and composition entropy",
        ),
        flag(
            "properties",
            "增列 9 项理化参数（单条未修饰链）",
            "Include 9 properties (unmodified chain)",
        ),
    ),
    "sequence-clean": tool(
        "记录文本清理",
        "Clean record text",
        "调整大小写、空白、数字、标题与换行。",
        "Normalize case, digits, spaces, headers and wrapping.",
        "TXT / FASTA",
        "TXT",
        field("case", "大小写", "Case", "keep", choices=("keep", "upper", "lower")),
        flag("strip-headers", "去掉标题", "Remove headers"),
        flag("remove-digits", "删除数字", "Remove digits"),
        flag("compact", "删除空白", "Remove whitespace"),
        flag("unwrap", "合并记录内换行", "Join record lines"),
        field(
            "convert",
            "字母转换",
            "Convert alphabet",
            "none",
            choices=("none", "dna-to-rna", "rna-to-dna"),
        ),
        flag("only-atgc", "仅保留 ATGC", "Keep only ATGC"),
        flag("reverse", "逐记录逆序", "Reverse records"),
        field(
            "complement",
            "逐记录互补",
            "Complement",
            "none",
            choices=("none", "dna", "rna"),
        ),
    ),
    "bed-extract": tool(
        "按 BED 提取片段",
        "BED subsequences",
        "按零起点、右端不含的范围读取记录，默认原方向。",
        "BED3/4 or stranded BED6, zero-based half-open.",
        "FASTA + BED",
        "FASTA",
        regions,
        flag("stranded", "按 BED6 方向", "Respect BED6 strand"),
    ),
    "gene-windows": tool(
        "滑动窗口统计",
        "Window counts",
        "按相交统计 gene，末尾窗口截短。",
        "Count overlapping GFF3 gene rows. Clip final windows.",
        "GFF3 + TSV (chrom, length)",
        "TSV",
        field("lengths", "长度表", "Lengths TSV", kind="file"),
        field("width", "窗口宽度", "Width", 1000, kind="int"),
        field("step", "步长", "Step", 1000, kind="int"),
    ),
    "interval-annotate": tool(
        "区间重叠明细",
        "Interval overlap details",
        "保留所有重叠和无匹配区间。",
        "Report every gene overlap and unmatched interval.",
        "GFF3 + BED",
        "TSV",
        regions,
    ),
    "interval-genes": tool(
        "区间标识符清单",
        "Interval identifiers",
        "首次遇到时保留相交 gene 的标识符。",
        "List unique overlapping gene IDs in encounter order.",
        "GFF3 + BED",
        "TSV",
        regions,
    ),
    "repeat-mask": tool(
        "区间掩蔽统计",
        "Interval masking",
        "重叠区间合并计数并保留原序列长度。",
        "Mask the union of BED intervals with N and summarize covered lengths.",
        "FASTA + BED",
        "ZIP (masked.fa, summary.tsv)",
        regions,
    ),
    "intron-gxf": tool(
        "外显子间隔导出",
        "Intron intervals",
        "按转录本合并外显子，输出相邻区段之间的内含子。",
        "Report gaps between merged exons grouped by transcript.",
        "GFF3 / GTF",
        "GFF3 / GTF",
        flag(
            "append", "保留原文件并加入内含子", "Keep input features and append introns"
        ),
    ),
}
LOCAL = {
    "form-builder": tool(
        "命令表单生成器",
        "CLI form builder",
        "可按行号清单或 all 批量导出表单包。按命令名或商店行号为已注册工具生成可导入 OGGI 的 JSON 表单，支持以逗号分隔多个工具生成连续工作流，也可按文件路径连接多个上游结果，或生成 HTML 预览和独立 Python/Tk 桌面包。导入后仍需预览及确认。",
        "Export store forms as ZIP or build an editable OGGI JSON form by command or store row (comma-separated for a workflow, optionally link multiple inputs by file path), HTML preview or standalone Python/Tk form.",
        "TSV (flag, label, default[, type, required, options]) + step for workflows / TXT (all or one #row per line)",
        "HTML / ZIP / JSON",
        field("program", "程序名、OGGI 命令或 #行号（多步用逗号分隔）", "Program, OGGI command or #row (comma-separated steps)", ""),
        flag("store-forms", "按商店行号导出（TXT 每行一个 #行号或 all，单行可选 OGGI 表单导出 JSON，程序名留空）", "Export store forms (TXT with #rows or all, combine one row with OGGI form for JSON, leave program blank)"),
        flag(
            "oggi-form", "生成 OGGI 原生表单（JSON）", "Build native OGGI form (JSON)"
        ),
        flag(
            "link-files",
            "按文件路径衔接多步输入（需 OGGI 原生表单）",
            "Link file inputs to previous outputs by path (native workflow only)",
        ),
        flag(
            "desktop",
            "生成可运行桌面表单（ZIP）",
            "Build standalone desktop form (ZIP)",
        ),
    ),
    "web-directory": tool(
        "网页收藏目录",
        "Web directory",
        "收藏、检索、编辑和导出网址，可附学术网站目录。",
        "Create a searchable bookmark page from an HTTP(S) link table.",
        "TSV (title, url)",
        "HTML",
        flag("starter", "附带常用学术网站", "Include research bookmarks"),
    ),
    "pubmed-summary": tool(
        "PubMed 结果汇总",
        "PubMed summary",
        "读取 PubMed 导出 CSV，按 PMID 去重并统计年份和期刊。",
        "Deduplicate PubMed CSV by PMID and summarize years and journals.",
        "CSV (PMID, Title, Journal, Publication Year)",
        "ZIP (articles.tsv, years.tsv, journals.tsv)",
    ),
    "rolling-draw": tool(
        "滚动抽选",
        "Rolling draw",
        "从自备名单生成离线滚动抽选页，逐次不放回。",
        "Build a local rolling draw without replacement from a distinct list.",
        "TXT (one item per line)",
        "HTML",
    ),
    "local-dictionary": tool(
        "离线词典",
        "Offline dictionary",
        "从词表生成离线词典。桌面版可直接搜索本地释义，或单独查询有道。",
        "Export a searchable dictionary. The desktop also supports live local and optional Youdao lookup.",
        "TSV (term, definition)",
        "HTML",
        flag(
            "youdao",
            "附有道查询链接（点击才联网）",
            "Include Youdao link (online on click)",
        ),
    ),
    "random-player": tool(
        "本地随机播放",
        "Local shuffle player",
        "从本地选择音频并随机播放。", "Shuffle user-selected local audio.", "TXT (title)",
        "HTML",
    ),
    "draw-overlay": tool(
        "图片标绘",
        "Image markup",
        "图片标绘可导出 PNG。直接标绘桌面请用应用菜单「标绘」或 Ctrl / Cmd + Shift + 9。",
        "Annotate PNG or JPEG. For desktop drawing use Annotate or Ctrl/Cmd + Shift + 9.",
        "PNG / JPEG",
        "HTML",
    ),
    "bed-intersect": tool(
        "BED 区间求交",
        "BED intersections",
        "对两份 BED 文件计算交集和重叠长度，使用零起点半开区间。",
        "Report intersections and lengths for two zero-based half-open BED files.",
        "BED + BED",
        "TSV",
        regions,
        flag("unmatched", "保留未命中", "Include unmatched intervals"),
    ),
    "set-enrichment": tool(
        "集合过度代表分析",
        "Over-representation analysis",
        "读取本地 GO GAF、KEGG LINK、GMT 或两列表，计算超几何上尾及 BH 校正，可导出交互报告。",
        "Use supplied term memberships, universe and selections for hypergeometric enrichment with BH adjustment.",
        "TSV / GAF 2.2 / KEGG LINK / GMT + TXT + TXT",
        "TSV / ZIP",
        field(
            "annotation",
            "注释格式",
            "Annotation format",
            "tsv",
            choices=("tsv", "gaf", "kegg", "gmt"),
        ),
        flag(
            "report",
            "输出交互报告和匹配明细（ZIP）",
            "Include explorer and matching details (ZIP)",
        ),
        field("universe", "背景列表", "Universe", kind="file"),
        field("selected", "选中列表", "Selection", kind="file"),
    ),
}
cutoff = field("max-p", "最大校正 P 值", "Maximum adjusted p-value", 0.05, kind="float")
effect = field(
    "effect", "最小绝对变化", "Minimum absolute log2 fold change", 1.0, kind="float"
)
r_profile = field(
    "r-profile",
    "R 环境（启用 R 时可选 auto 自动检查依赖）",
    "R profile (auto checks dependencies for R tasks)",
    "standard",
    choices=("standard", "auto", "default", "seurat"),
)
REPORTS = {
    "cell-counts": tool(
        "单细胞计数概览",
        "Cell count overview",
        "汇总计数，或用本机 Seurat 对已有矩阵进行质控、降维、聚类和交互浏览。",
        "Summarize integer counts or run local Seurat on an existing count matrix.",
        matrix,
        "TSV / ZIP",
        flag(
            "seurat", "Seurat 分析报告（ZIP，需 R）", "Seurat report (ZIP, requires R)"
        ),
        field(
            "min-features", "最低检出特征数", "Minimum detected features", 1, kind="int"
        ),
        field("pcs", "主成分数", "Principal components", 10, kind="int"),
        field("resolution", "聚类分辨率", "Clustering resolution", 0.8, kind="float"),
        r_profile,
    ),
    "weighted-adjacency": tool(
        "加权网络邻接矩阵",
        "Weighted adjacency",
        "按行计算加权邻接矩阵，可导出拓扑重叠、候选幂、固定或动态剪枝和交互报告。",
        "Weighted Pearson adjacency with optional topological overlap, power selection and static or dynamic modules.",
        matrix,
        "TSV / ZIP",
        field("power", "幂指数", "Power", 6, kind="int"),
        flag("signed", "有符号网络", "Signed adjacency"),
        flag(
            "modules",
            "模块报告（ZIP，最多 500 行）",
            "Module report (ZIP, up to 500 rows)",
        ),
        flag(
            "auto-power",
            "自动选幂（未达标则沿用手动幂）",
            "Select power or retain manual power if no fit passes",
        ),
        field(
            "fit-cutoff", "自动选幂 R² 阈值", "Auto-power R² cutoff", 0.85, kind="float"
        ),
        flag(
            "dynamic",
            "动态剪枝（需 R 和 dynamicTreeCut）",
            "Hybrid cut with R dynamicTreeCut",
        ),
        field(
            "deep-split",
            "动态剪枝深度（0–4）",
            "Dynamic deep split (0–4)",
            2,
            kind="int",
        ),
        field("cut-height", "固定剪枝高度", "Static cut height", 0.25, kind="float"),
        field("min-size", "最小模块行数", "Minimum module size", 2, kind="int"),
        r_profile,
    ),
    "contrast-summary": tool(
        "批量差异结果统计",
        "Contrast summary",
        "汇总已有对比结果，可交互切换分组、调整阈值和导出筛选表。",
        "Summarize already computed contrast results. Does not fit models.",
        "TSV (contrast, id, log2FoldChange, padj)",
        "TSV / HTML",
        cutoff,
        effect,
        flag(
            "interactive",
            "交互火山图与结果表（HTML）",
            "Interactive volcano and results (HTML)",
        ),
    ),
    "volcano-plot": tool(
        "差异结果火山图",
        "Volcano plot",
        "绘制已有差异结果，或按 ID 比较多组方向、交集与缺失情况。",
        "Plot existing results or compare directions and overlaps across contrasts.",
        "TSV (id, log2FoldChange, padj)",
        "SVG / HTML / ZIP",
        flag(
            "compare",
            "多组比较报告（ZIP，需 contrast 列）",
            "Compare contrasts (ZIP, requires contrast column)",
        ),
        cutoff,
        effect,
        flag(
            "interactive",
            "交互火山图与结果表（HTML）",
            "Interactive volcano and results (HTML)",
        ),
    ),
    "ranked-sets": tool(
        "排序集合得分",
        "Ranked set scores",
        "从已有排序和成员表计算加权得分。",
        "Compute weighted scores from existing ranked sets.",
        "TSV (item, score) + TSV (term, item)",
        "TSV",
        field("sets", "集合表", "Memberships", kind="file"),
    ),
    "interval-view": tool(
        "区间轨道图",
        "Interval tracks",
        "绘制分轨 SVG，或生成可缩放和检索的本地 IGV 页面。HTML 包含所有输入区间。",
        "Render a static BED diagram or an offline IGV browser embedding all intervals.",
        "BED3/4",
        "SVG / HTML",
        flag("interactive", "IGV 交互浏览（输出 HTML）", "Browse in IGV (HTML output)"),
    ),
    "tree-diagram": tool(
        "树形图",
        "Tree diagram",
        "输出树的拓扑 SVG 图。",
        "Render the topology as an SVG.",
        "Newick",
        "SVG",
    ),
    "block-ribbons": tool(
        "区块连线图",
        "Block ribbons",
        "绘制区块对应关系。可从 13 列坐标报告自动布局或指定布局表，绘制两轨或三轨、标注并筛选。",
        "Plot existing blocks, or infer/supply a layout to render two or three tracks from existing coordinate reports.",
        "TSV (start1, end1, start2, end2) / COORDS (optional layout TSV)",
        "SVG / HTML",
        flag(
            "auto-layout",
            "从 13 列坐标报告读取轴长",
            "Read lengths from 13-column coordinates",
        ),
        field(
            "layout",
            "轨道布局（可选，track、id、length）",
            "Optional layout TSV (track, id, length)",
            "",
            kind="file",
        ),
        field(
            "second",
            "第二份坐标报告（可选）",
            "Optional second coordinate report",
            "",
            kind="file",
        ),
        field(
            "marks",
            "区间标注表（可选）",
            "Optional marks TSV (track, id, start, end, label)",
            "",
            kind="file",
        ),
        flag(
            "interactive", "交互筛选及导出（坐标报告）", "Interactive HTML with layout"
        ),
    ),
}
TRANSFER = {
    "plugin-status": tool(
        "插件迁移状态",
        "Plugin migration status",
        "按实现方式、迁移状态和命令筛选。导出 HTML 看板或 TSV 逐项清单，只检查路径，不运行后端。",
        "Audit implementation modes, registrations and executable paths. Export HTML or TSV.",
        "TSV (插件迁移进度，目录差异模式请使用完整清单)",
        "HTML / TSV",
        flag("catalog-gaps", "与本机完整目录比对，仅列缺口和清单差异", "Compare with installed catalog and show gaps only"),
    ),
    "slides-export": tool(
        "演示文稿导出",
        "Presentation export",
        "默认用 LibreOffice 和 pdftoppm 导出 PDF 与 PNG。image-pdf 将渲染页合成图片 PDF，native 仅用 Rust 处理每页一张全幅不透明 PNG 或 JPEG 的 PPTX。layers 支持纯 Rust 多图层 PNG 和 JPEG、透明叠加、裁剪、翻转和旋转，可按嵌套图片组合的位置、缩放与方向导出。支持纯色无边框矩形、椭圆、菱形、圆角矩形、三角形、箭头和流程图符号等 27 种预设，支持透明度及指定形状的数值调整。可用本机字体绘制矩形与圆角矩形内显式设置字号和颜色的中英文横排文字，支持分段、粗体与对齐。",
        "Office exports PDF and PNG. image-pdf flattens rendered pages. Native Rust accepts a single full-slide opaque PNG or JPEG per slide. Layers composites PNG and JPEG pictures with transparency, cropping, flips, rotation and nested picture groups in Rust. Supports 27 borderless RGB presets including rounded rectangles, triangles, arrows and flowchart symbols, with opacity and selected literal adjustments. Render explicit horizontal Latin and Chinese text runs in rectangles with local fonts, alignment, bold and paragraph breaks.",
        "PPTX",
        "ZIP (slides.pdf, page-*.png)",
        field(
            "render",
            "渲染模式",
            "Render mode",
            "office",
            choices=("office", "image-pdf", "native", "layers"),
        ),
        field("dpi", "分辨率", "DPI", 120, kind="int"),
    ),
    "paper-fetch": tool(
        "公开论文批量获取",
        "Public paper downloads",
        "每行一个 arXiv 新式编号、摘要或 PDF 链接，或 PLOS ONE 论文 DOI。默认只生成清单，最多 20 篇。",
        "One modern arXiv ID or URL, or PLOS ONE DOI per line. Up to 20 distinct papers. Offline unless --fetch.",
        "TXT (arXiv / PLOS ONE)",
        "ZIP (manifest.tsv, optional PDF)",
        flag("fetch", "联网下载公开 PDF", "Download public PDFs"),
    ),
    "video-fetch": tool(
        "公开视频获取",
        "Public video retrieval",
        "输入一条有权保存的 YouTube 或 Bilibili 视频链接。默认仅核验地址。下载需 yt-dlp，分轨合并需 FFmpeg。",
        "One authorized public YouTube or Bilibili video. Validate offline by default, --fetch uses yt-dlp.",
        "TXT (one URL)",
        "ZIP (manifest.tsv, optional video)",
        field(
            "resolution",
            "最高分辨率（高度）",
            "Maximum height",
            "auto",
            choices=("auto", "360", "480", "720", "1080"),
        ),
        flag("fetch", "联网下载有权保存的视频", "Retrieve authorized video"),
    ),
}
FORMATS = {
    "domain-extract": tool(
        "提取已注释的保守结构域",
        "Extract annotated conserved domains",
        "按指定条目从蛋白 FASTA 提取已有注释区间。坐标从 1 开始，含两端。ZIP 附坐标、重复命中选择和缺失清单。",
        "Extract one annotated domain from protein FASTA using inclusive one-based coordinates. ZIP includes an audit table.",
        "Protein FASTA + interpro-table TSV / matches.tsv / ZIP",
        "FASTA / ZIP",
        field("matches", "注释表或注释 ZIP", "Annotation table or ZIP", kind="file"),
        field("domain", "结构域编号", "Domain accession"),
        field(
            "by",
            "匹配字段",
            "Match column",
            "signature",
            choices=("signature", "interpro"),
        ),
        field(
            "copies",
            "重复命中（全部、最长、仅允许单次）",
            "Copies",
            "all",
            choices=("all", "longest", "strict"),
        ),
        flag("report", "附带提取记录（输出 ZIP）", "Include extraction audit (ZIP)"),
    ),
    "ani-matrix": tool(
        "FastANI 比较与矩阵",
        "FastANI comparisons and matrix",
        "默认汇总五列表。pair 比较两份 FASTA，batch 比较 ZIP 中的所有 FASTA。输出有向矩阵、覆盖比例和明细。",
        "Reshape a five-column table, compare two FASTA files or compare all FASTA members of a ZIP using local FastANI.",
        "FastANI TSV / FASTA / ZIP",
        "TSV / ZIP",
        field("mode", "模式", "Mode", "summary", choices=("summary", "pair", "batch")),
        field(
            "other",
            "第二份 FASTA（pair 必填）",
            "Other FASTA (pair only)",
            "",
            kind="file",
        ),
        field("threads", "线程数", "Threads", 1, kind="int"),
    ),
    "interpro-table": tool(
        "InterPro 与 SMART 批量注释",
        "InterPro and SMART batch annotations",
        "可整理 InterProScan TSV、JSON 或 XML，支持多文件 ZIP 分别处理及汇总，可按来源条目和已有 IPR 关联导出跨报告计数矩阵，保留不连续片段，也可合并 SMART 和 InterPro 报告 ZIP，绘制结构域图并比较覆盖率。本地报告可选 SMART 来源或按明确的 IPR 关联汇总覆盖。可用本地 entry.list 核对已有 IPR 编号及类型。可复用同来源旧报告、保留已完成项并列出待重试编号，也可离线合并重试报告并检查冲突。续查时核对查询日志、响应和重试清单。合并报告时按来源保留待重试编号。联网模式只向 EMBL-EBI 查询公开 UniProt 登录号的已有注释，不上传序列。",
        "Resume a prior public lookup report, retain completed records, list pending IDs and merge a separate retry report. Filter SMART or summarize explicit IPR coverage. Process a ZIP of independent TSV, JSON or XML reports with a combined index and optional per-entry count matrix. Plot annotations from local InterProScan TSV, JSON or XML, compare cached SMART and InterPro reports, resolve existing IPR links with entry.list or fetch public UniProt annotations via EMBL-EBI. Check cached lookup logs and retry lists against saved responses. Retain per-source retry lists in merged reports.",
        "InterProScan TSV, JSON or XML (.gz) / OGGI annotation ZIP / UniProt IDs (TXT)",
        "TSV / ZIP",
        field(
            "database",
            "数据来源",
            "Database",
            "local",
            choices=("local", "smart", "interpro"),
        ),
        field(
            "evidence",
            "本地报告筛选（smart 来源或 ipr 明确关联）",
            "Local report filter (SMART source or explicit IPR links)",
            "all",
            choices=("all", "smart", "ipr"),
        ),
        flag(
            "architecture",
            "结构域图与覆盖率报告（ZIP）",
            "Domain architecture and coverage report (ZIP)",
        ),
        flag(
            "report-batch",
            "多文件 ZIP 分别处理并汇总（需结构域图，TSV、JSON 或 XML）",
            "Index independent TSV, JSON or XML reports from ZIP (requires architecture)",
        ),
        flag(
            "entry-matrix",
            "跨报告条目计数矩阵（需多文件 ZIP 汇总）",
            "Count identifiers per entry across reports (requires --report-batch)",
        ),
        field(
            "entry-list",
            "条目类型表 entry.list（本地结构域图，可选）",
            "InterPro entry.list (local architecture only)",
            "",
            kind="file",
        ),
        field(
            "compare-report",
            "对照注释 ZIP（需结构域图）",
            "Second annotation ZIP (requires architecture)",
            "",
            kind="file",
        ),
        field("resume-report", "复用同来源查询 ZIP（选 smart 或 interpro，未勾选联网时只读缓存）", "Reuse a previous lookup ZIP from the selected database, offline unless fetch is enabled", "", kind="file"),
        field("retry-report", "单独重试的查询 ZIP（需同来源旧报告）", "Separate retry ZIP from the same database (requires resume report)", "", kind="file"),
        flag("keep-completed", "保留完整编号并导出待重试清单", "Keep complete accessions and export pending IDs"),
        flag(
            "fetch",
            "联网发送公开登录号至 EMBL-EBI",
            "Send public accessions to EMBL-EBI",
        ),
    ),
    "annotation-lookup": tool(
        "蛋白注释关联",
        "Protein annotation lookup",
        "按 ID 查表或联网查询 InterPro。也可提供参考 FASTA，运行 DIAMOND 或导入命中表，输出候选注释和冲突清单。",
        "Join IDs, fetch InterPro, or review candidate labels from local DIAMOND hits against reference FASTA.",
        "TXT + TSV (id, annotation) / UniProt IDs / protein FASTA",
        "TSV / ZIP",
        *DIAMOND_FIELDS,
        field(
            "reference",
            "本地参考蛋白 FASTA（标题描述作默认注释）",
            "Reference FASTA (descriptions supply default labels)",
            "",
            kind="file",
        ),
        field(
            "hits",
            "导入已有 DIAMOND 十二列表（无需运行）",
            "Reuse DIAMOND 12-column hits",
            "",
            kind="file",
        ),
        field(
            "mapping",
            "本地注释表（按 ID 查表必选，提供后覆盖参考描述）",
            "Mapping TSV (overrides reference descriptions)",
            "",
            kind="file",
        ),
        flag(
            "fetch",
            "联网发送公开登录号至 EMBL-EBI",
            "Send public accessions to EMBL-EBI",
        ),
    ),
    "alignment-summary": tool(
        "MAFFT 多序列比对与统计",
        "MAFFT alignment and summary",
        "summary 统计已有比对。选择其他策略后用本地 MAFFT 比对 FASTA，输出对齐文件或含统计和日志的 ZIP。",
        "Summarize aligned FASTA or run local MAFFT and export aligned FASTA or a ZIP with statistics and log.",
        "FASTA",
        "TSV / FASTA / ZIP",
        field(
            "strategy",
            "比对策略",
            "Strategy",
            "summary",
            choices=("summary", "auto", "fftns2", "linsi", "ginsi", "einsi"),
        ),
        field(
            "kind",
            "序列类型",
            "Sequence type",
            "auto",
            choices=("auto", "dna", "protein"),
        ),
        field("threads", "线程数（0 为串行）", "Threads (0 for serial)", 0, kind="int"),
    ),
    "sam-flags": tool(
        "SAM 标志统计与格式转换",
        "SAM flags and conversion",
        "默认汇总 SAM 文本。可用 SAMtools 统计、转换和排序。markdup 重新标记重复记录，保留全部记录并输出索引和统计。indexed 输出排序文件、CSI 索引、统计和可选区间记录。",
        "Summarize SAM text or use SAMtools for flagstat, conversion and coordinate sorting. Markdup re-marks duplicates and keeps all records. Call from SAM/BAM using diploid defaults or normalize against a reference and split multiallelic sites. Indexed mode packages sorted data, CSI, counts and an optional region.",
        "SAM / BAM",
        "TSV / SAM / BAM / ZIP",
        field(
            "mode",
            "操作（indexed 和 markdup 输出 ZIP）",
            "Action (indexed and markdup write ZIP)",
            "summary",
            choices=("summary", "flagstat", "sam", "bam", "sort", "indexed", "markdup"),
        ),
        field(
            "region",
            "可选区间（indexed 或 markdup，例 chr1:1-100，含两端）",
            "Optional region (indexed or markdup, chr1:1-100 inclusive)",
            "",
        ),
    ),
    "vcf-summary": tool(
        "BCFtools 变异检测与 VCF 管理",
        "BCFtools variant calling and VCF management",
        "默认按染色体汇总 VCF 文本。可用 BCFtools 统计、转换和排序。filter 按 FILTER 和可选 QUAL 筛选并输出 VCF。call 从 SAM/BAM 生成 VCF，默认二倍体。normalize 结合参考校验、左对齐并拆分多等位记录。indexed 输出排序文件、CSI 索引、统计和可选区间记录。",
        "Use BCFtools for stats, conversion, sorting or FILTER and QUAL selection. Call from SAM/BAM using diploid defaults or normalize against a reference and split multiallelic sites. Indexed mode packages sorted data, CSI, counts and an optional region.",
        "VCF / VCF.GZ / BCF / SAM / BAM",
        "TSV / TXT / VCF / VCF.GZ / BCF / ZIP",
        field(
            "mode",
            "操作（indexed 输出 ZIP）",
            "Action (indexed writes ZIP)",
            "summary",
            choices=(
                "summary",
                "stats",
                "vcf",
                "vcf.gz",
                "bcf",
                "sort",
                "indexed",
                "filter",
                "normalize",
                "call",
            ),
        ),
        field(
            "reference",
            "参考 FASTA（仅 call 或 normalize 必填）",
            "Reference FASTA (call or normalize only)",
            "",
            kind="file",
        ),
        flag("report", "VCF 和统计（call 或 normalize，ZIP）", "VCF and counts (call or normalize, ZIP)"),
        field(
            "region",
            "可选区间（仅 indexed，例 chr1:1-100，含两端）",
            "Optional region (indexed only, chr1:1-100 inclusive)",
            "",
        ),
        field(
            "filter-status",
            "filter 保留的状态",
            "FILTER in filter mode",
            "pass",
            choices=("pass", "pass-or-missing", "any"),
        ),
        field(
            "min-qual",
            "filter 最低 QUAL（-1 表示不限）",
            "Minimum QUAL in filter mode (-1 disables)",
            -1,
            kind="float",
        ),
    ),
    "tabular-hits": tool(
        "DIAMOND 蛋白比对与汇总",
        "DIAMOND protein alignment and summary",
        "默认汇总十二列表。勾选 DIAMOND 后将蛋白 FASTA 与自身或另一份本地蛋白集比较，输出明细、汇总和日志。",
        "Summarize existing hits or run DIAMOND on local protein FASTA against itself or another protein file.",
        "12-column TSV / protein FASTA",
        "TSV / ZIP",
        *DIAMOND_FIELDS,
        field(
            "reference",
            "参考蛋白 FASTA（留空时与自身比较）",
            "Reference protein FASTA (optional)",
            "",
            kind="file",
        ),
    ),
    "paf-differences": tool(
        "Genome VarScan 差异报告",
        "Genome VarScan difference report",
        "复用双图报告时核对 PAF 数据行摘要和筛选阈值，可显式兼容旧报告或补标签副本。读已有 minimap2 PAF 的 cs 标签，列出差异区间。报告模式可复用 gfa-view 双图比较 ZIP，按原行号核对筛选并标明缺失标签。可按目标或查询汇总去重覆盖区间长度和各类事件数，跳转到原记录。",
        "Check full PAF records and filters on graph reuse. Explicitly opt in to legacy reports or changed tags. Read existing minimap2 PAF cs tags and list difference intervals. Report mode can reuse a gfa-view comparison ZIP, cross-check rows and label missing tags. Group by target or query, inspect interval unions and event counts, and jump to individual records.",
        "PAF / PAF.GZ (cs:Z)",
        "TSV / ZIP",
        flag("allow-unverified-tags", "兼容旧双图报告或补标签副本（标签未核验）", "Allow legacy graph reports or modified optional tags (unverified)"),
        field(
            "graph-report",
            "双图比较 ZIP（须勾选交互报告）",
            "Graph comparison ZIP (requires report)",
            "",
            kind="file",
        ),
        flag("report", "交互报告（ZIP）", "Interactive report (ZIP)"),
    ),
    "paf-summary": tool(
        "Miniprot 本地比对与 PAF 汇总",
        "Local Miniprot and PAF summary",
        "默认汇总已有 PAF。填写参考 FASTA 后，用 Miniprot 将蛋白 FASTA 比对到参考，输出 PAF 或含 PAF 的 GFF3。",
        "Summarize PAF or supply a reference to map protein FASTA with local Miniprot to PAF or GFF3 with embedded PAF.",
        "PAF / protein FASTA (.gz) + reference FASTA (.gz)",
        "TSV / PAF / GFF3",
        field(
            "reference",
            "参考 FASTA（可选，启用 Miniprot）",
            "Reference FASTA (optional, run Miniprot)",
            "",
            kind="file",
        ),
        field("threads", "线程数", "Threads", 1, kind="int"),
        flag("gff", "输出 GFF3（含 PAF）", "GFF3 with embedded PAF"),
    ),
    "psl-summary": tool(
        "BLAT 本地比对与 PSL 汇总",
        "Local BLAT and PSL summary",
        "默认汇总带标准表头或无表头的 PSL。填写参考 FASTA 后用本地 BLAT 比对查询 FASTA，报告模式保留未命中的查询。",
        "Summarize PSL with or without its standard header or supply a reference FASTA to run local BLAT on query FASTA. Reports include unmatched queries.",
        "PSL / FASTA (.gz) + reference FASTA (.gz)",
        "TSV / PSL / ZIP",
        field(
            "reference",
            "参考 FASTA（可选，启用 BLAT）",
            "Reference FASTA (optional, run BLAT)",
            "",
            kind="file",
        ),
        flag(
            "report",
            "比对结果与查询统计（ZIP）",
            "BLAT results and query summary (ZIP)",
        ),
    ),
    "peak-summary": tool(
        "MACS2 峰检测与统计",
        "MACS2 peak calling and summary",
        "默认汇总已有窄峰或宽峰。选择 BED6 或三列片段模式后调用本地 MACS2，需填写有效基因组大小。",
        "Summarize narrowPeak or broadPeak. Run MACS2 on BED6 or three-column fragments with an explicit effective genome size.",
        "narrowPeak / broadPeak / BED6 / MACS2 BEDPE",
        "TSV / ZIP",
        field(
            "mode",
            "输入模式（fragments 为三列区间）",
            "Mode (fragments for three columns)",
            "summary",
            choices=("summary", "fragments", "bed6"),
        ),
        field(
            "control",
            "对照区间表（可选）",
            "Control intervals (optional)",
            "",
            kind="file",
        ),
        field(
            "genome-size",
            "有效基因组大小（bp）",
            "Effective genome size (bp)",
            0,
            kind="int",
        ),
        field("qvalue", "q 值上限", "Q-value cutoff", 0.05, kind="float"),
        flag("broad", "宽峰模式", "Broad peaks"),
        field("broad-cutoff", "宽峰阈值", "Broad cutoff", 0.1, kind="float"),
        field(
            "extension",
            "BED6 固定扩展长度（0 自动建模）",
            "BED6 extension (0 for model)",
            0,
            kind="int",
        ),
    ),
    "fimo-summary": tool(
        "FIMO 报表汇总",
        "FIMO result summary",
        "汇总已有 FIMO 表。报告可比较两表的记录数、名称交集、最小 P 和 Q 值，并导出气泡图数据。批量模式按 ZIP 内表格顺序核对记录数、缺失值和跨表重复项。",
        "Summarize existing FIMO tables. Compare counts, shared names and minimum p/q values and export bubble chart data. Audit row totals, missing values and overlap across archived tables.",
        "FIMO TSV / TSV.GZ / ZIP",
        "TSV / ZIP",
        field(
            "other",
            "第二份 FIMO 表（需报告）",
            "Second FIMO table (requires report)",
            "",
            kind="file",
        ),
        flag("report", "离线统计报告（ZIP）", "Offline report (ZIP)"),
        flag(
            "collection",
            "多表 ZIP 核对（单独使用）",
            "Audit a ZIP of tables (standalone)",
        ),
    ),
}
EXTRA = {
    "tree-root": tool(
        "外群或 MAD 定根",
        "Outgroup or MAD rooting",
        "指定外群，或留空并勾选最小祖先偏差定根。要求枝长完整、内部无标签、无注释。",
        "Choose one outgroup or use minimal ancestor deviation. Branch lengths required.",
        "Newick",
        "Newick",
        field("outgroup", "外群叶名称", "Outgroup tip", ""),
        flag("mad", "最小祖先偏差定根", "Minimal ancestor deviation"),
    ),
    "tree-support": tool(
        "FastTree 建树与支持度",
        "FastTree inference and support",
        "summary 汇总已有树。选择模型后由本地 FastTree 从已对齐的 FASTA 建树，输出 NWK 或含支持度和日志的 ZIP。",
        "Summarize a Newick tree or infer a tree from aligned FASTA using local FastTree. ZIP includes support and log.",
        "Newick / aligned FASTA",
        "TSV / NWK / ZIP",
        field(
            "model",
            "模式（JC、GTR 为核酸，其余模型为蛋白）",
            "Mode (JC/GTR for nucleotides)",
            "summary",
            choices=("summary", "jc", "gtr", "jtt", "wag", "lg"),
        ),
        field(
            "resamples",
            "局部支持度重采样次数（0 关闭）",
            "Local support resamples (0 disables)",
            1000,
            kind="int",
        ),
        flag("gamma", "Gamma 分支长度校正", "Gamma branch length correction"),
    ),
    "set-similarity": tool(
        "多组成员相似度",
        "Group similarity",
        "比较成员集合、汇总已有坐标报告，或从多组 FASTA 调用 MUMmer 逐对比较并生成交互总览。可保存、合并、按组导出坐标项目，统计共同覆盖并列出缺失比较。可按参考组检查区块顺序和方向，查看两两覆盖矩阵、独有区间长度和方向并列统计。双轴连带图可对照入选链和备选链，追溯原行并导出 SVG。成员表支持 Jaccard 聚类树、交互矩阵和差异明细，可按出现组数、必含组和排除组查找多组精确交集。可重开聚类或交集 ZIP，按组名单重新聚类。可查看不同选组数下的平均并集与交集曲线。计数矩阵模式按加权 Jaccard 比较各组，可重开计数聚类或交集 ZIP，使用原始计数，也可读取多报告家族计数 ZIP。",
        "Compare weighted count matrices or sets, browse existing reports, or compare all FASTA groups in a ZIP using MUMmer. Save, merge and subset coordinate projects and inspect shared coverage, missing comparisons and ordered blocks on both strands. Cluster membership tables by Jaccard distance and filter exact intersections by group count, required and excluded groups. Reopen membership ZIPs and recluster selected groups. Explore mean union and intersection sizes across subset sizes. Inspect pairwise reference coverage, exclusive spans and tied directions. Compare selected and alternative chains on linked axes, inspect source lines and export SVG.",
        "TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / OGGI membership ZIP / ZIP (manifest.tsv + coords or FASTA files)",
        "TSV / ZIP",
        field("coverage-view", "已保存的覆盖矩阵视图（JSON，需勾选覆盖矩阵）", "Saved coverage view (JSON, requires coverage matrix)", "", kind="file"),
        flag("coverage-matrix", "已有比较报告的双向覆盖矩阵（需 --comparisons）", "Directional coverage matrix (requires --comparisons)"),
        flag("copy-counts", "计数矩阵 · 加权 Jaccard（TSV 或计数聚类、交集或多报告家族 ZIP）", "Count matrix · weighted Jaccard (TSV or count ZIP)"),
        flag(
            "cluster-sets",
            "成员表聚类与交互矩阵（TSV 或成员 ZIP 输入，ZIP 输出）",
            "Cluster member sets (TSV or membership ZIP to ZIP)",
        ),
        flag(
            "assemblies",
            "多组 FASTA 逐对比较（ZIP 输入及输出）",
            "Pairwise MUMmer comparison of FASTA files in ZIP",
        ),
        field("threads", "MUMmer 线程数", "MUMmer threads", 1, kind="int"),
        flag(
            "comparisons",
            "多组坐标报告（ZIP 输入及输出）",
            "Multi-group coordinate reports (ZIP input and output)",
        ),
        flag(
            "save-project",
            "保存可重开的项目（需坐标报告模式）",
            "Save reusable project (requires comparisons)",
        ),
        field(
            "project-add",
            "合并第二份坐标 ZIP（需坐标报告模式）",
            "Merge second coordinate ZIP (requires comparisons)",
            "",
            kind="file",
        ),
        field(
            "project-groups",
            "保留组名 TXT（每行一个，坐标报告或成员聚类）",
            "Retain listed groups (one per line, comparisons or clustering)",
            "",
            kind="file",
        ),
        flag(
            "ordered-blocks",
            "检查区块顺序与方向（需指定共同覆盖参考组）",
            "Inspect ordered blocks in both orientations (requires shared reference)",
        ),
        field(
            "shared-reference",
            "共同覆盖参考组名（可选，区分大小写）",
            "Shared coverage reference group (optional, case sensitive)",
            "",
        ),
    ),
    "r-packages": tool(
        "R 包可用性",
        "R package check",
        "查询 R 包版本，诊断工具运行环境与加载状态，可导出快照、离线核对依赖，或对比基线查看包变动和检查结果变化。可用 Rust 直接扫描 OGGI 管理的包目录，无需启动 R。可按工具和模式核对两套环境的依赖。",
        "Check R packages, probe runtimes, save snapshots, audit dependencies offline or compare versions and checks against a baseline. Scan managed DESCRIPTION files without starting R and audit per-tool requirements.",
        "TXT (one package per line)",
        "TSV / ZIP",
        flag(
            "runtime-report",
            "诊断 OGGI 的 R 运行环境（ZIP）",
            "Probe OGGI R runtimes (ZIP)",
        ),
        flag(
            "snapshot",
            "导出两个 R 环境的依赖快照（ZIP）",
            "Capture R dependency snapshots (ZIP)",
        ),
        flag(
            "tool-checks",
            "按 OGGI 工具核对依赖（配合快照或包目录扫描）",
            "Check OGGI tool dependencies with a snapshot or library scan",
        ),
        flag(
            "scan-libraries",
            "扫描 OGGI 管理的 R 包目录（ZIP，无需启动 R）",
            "Scan OGGI-managed libraries (ZIP, no R process)",
        ),
        field(
            "from-snapshot",
            "离线复核快照（ZIP，无需 R）",
            "Audit a saved snapshot (ZIP, no R required)",
            "",
            kind="file",
        ),
        field(
            "baseline-snapshot",
            "对比基线 ZIP（配合导出快照、扫描包目录或离线复核）",
            "Baseline ZIP for snapshot capture or offline audit",
            "",
            kind="file",
        ),
    ),
    "count-contrast": tool(
        "计数对比与批量分析",
        "Count comparisons and batch models",
        "默认导出两组均值，可选两组 DESeq2 或批量 DESeq2、edgeR 与交互报告。",
        "Summarize two groups or compare each group to the reference with local DESeq2 and/or edgeR.",
        "TSV (id + samples) + TSV (sample, group)",
        "ZIP (two-group or batch reports)",
        field("groups", "分组表", "Group table", kind="file"),
        field("reference", "参照组", "Reference group"),
        flag("deseq2", "仅两组 DESeq2（批量时不勾选）", "Two-group DESeq2 only"),
        field(
            "batch",
            "批量模型（各组相对参照组）",
            "Batch models vs reference",
            "off",
            choices=("off", "DESeq2", "edgeR", "both"),
        ),
        r_profile,
    ),
    "valley-post": tool(
        "风谷邮差",
        "Valley Post",
        "用首行标题和其余行的信件生成原创离线跑酷小游戏，跳过木栏后读信。信件保存在 HTML 中，不能用于保密。",
        "Create a local courier runner from a title and a note. The note is embedded in the HTML, not encrypted.",
        "TXT (title + note)",
        "HTML",
        field("seed", "赛道种子", "Course seed", "42"),
        field("pace", "节奏", "Pace", "easy", choices=("easy", "brisk")),
    ),
    "tile-survey": tool(
        "星图探测",
        "Starfield survey",
        "读取标题生成离线推理小游戏。打开相邻数字格，标记隐藏星点。",
        "Generate an original logic board with hidden stars, safe opening and flags.",
        "TXT (title or ID/URL + optional label)",
        "HTML",
        field("seed", "布局种子", "Board seed", "42"),
    ),
}
IMPORTS = {
    "restore-sam": tool(
        "HISAT2 区域比对与坐标恢复",
        "Regional HISAT2 mapping and coordinate restoration",
        "默认恢复已有 SAM 的区域坐标。填写完整参考 FASTA 时，输入单端或双端读段，按分段表提取区域并运行 HISAT2，输出原参考坐标的 SAM。",
        "Restore an existing SAM or provide a full reference FASTA to extract slices, map single or paired reads using HISAT2 and restore coordinates.",
        "SAM / FASTQ / FASTA (.gz) + regions TSV (region, chrom, start, end, length)",
        "SAM",
        field(
            "regions",
            "正向分段表（零起点，右端不含）",
            "Forward slice table (zero-based, half-open)",
            kind="file",
        ),
        field(
            "reference",
            "完整参考 FASTA（可选，启用 HISAT2）",
            "Full reference FASTA (optional, run HISAT2)",
            "",
            kind="file",
        ),
        field("mate", "另一端读段（可选）", "Mate file (optional)", "", kind="file"),
        field("format", "读段格式", "Read format", "fastq", choices=("fastq", "fasta")),
        field("threads", "线程数", "Threads", 1, kind="int"),
    ),
    "restore-gff": tool(
        "Miniprot 区域比对与坐标恢复",
        "Regional Miniprot mapping and coordinate restoration",
        "从分段表恢复已有 GFF3 和内嵌 PAF。填写完整参考 FASTA 时，输入改为蛋白 FASTA，自动提取分段、运行 Miniprot 并恢复坐标。",
        "Restore GFF3 and PAF coordinates or provide full reference FASTA to extract slices, map proteins with Miniprot and restore coordinates.",
        "GFF3 / protein FASTA + reference FASTA (.gz) + TSV (region, chrom, start, end, length)",
        "GFF3",
        field(
            "regions",
            "正向分段表（零起点，右端不含）",
            "Forward slice table (zero-based, half-open)",
            kind="file",
        ),
        field(
            "reference",
            "参考 FASTA（可选，启用 Miniprot）",
            "Reference FASTA (optional, run Miniprot)",
            "",
            kind="file",
        ),
        field("threads", "线程数", "Threads", 1, kind="int"),
    ),
    "trim-polya": tool(
        "Poly(A) 尾部修剪",
        "Poly(A) trimming",
        "逐条修剪 FASTA 或 FASTQ 的末端 A，或起始 T。同步裁剪质量值。输出同格式文件或带逐条记录的 ZIP。",
        "Trim terminal A or leading T in FASTA or FASTQ, preserving quality offsets. ZIP includes an audit table.",
        "FASTA / FASTQ (.gz)",
        "FASTA / FASTQ (.gz) / ZIP",
        field("end", "修剪位置", "End", "tail-a", choices=("tail-a", "head-t", "both")),
        field("min-tail", "最短尾长", "Minimum tail length", 3, kind="int"),
        field("min-keep", "最短保留长度", "Minimum retained length", 1, kind="int"),
        flag("exact", "仅修剪连续相同字符", "Exact runs only"),
    ),
    "family-members": tool(
        "家族注释成员初筛",
        "Family membership from annotations",
        "多报告模式按家族和报告统计入选记录数，证据不全的列标为 NA。可将完整报告 ZIP 交给多组成员相似度或集合交集图。从 InterPro 或混合注释包按家族归组，合并重复片段，支持多家族筛选和蛋白、基因矩阵。可用本地 entry.list 读取 SMART 报告或 InterProScan TSV 已标注的 IPR 编号。支持 JSON、XML 和带类型信息的报告 ZIP。可直接读取 OGGI 多报告 ZIP，按报告编号区分同名标识。可按报告区分同名基因，并列出缺失证据的记录数。自动核对包内条目及来源，筛选时缺失的记录在矩阵中标为 NA。保留部分查询的待重试编号和失败原因，按 NA 计入矩阵，并核对原始响应。可读取混合报告中的分来源重试清单。不预测新成员。",
        "Count selected records per family and report, preserving unavailable counts as NA. Group InterPro family records from InterProScan JSON or XML, single or mixed reports, resolve existing IPR links from SMART or InterProScan using entry.list, read OGGI batch ZIPs with report-scoped IDs, verify embedded report tables, keep excluded IDs as NA and export protein and gene matrices. Optionally scope gene names to each report and count missing evidence. Verify saved query responses and retain unresolved IDs as NA with retry reasons. Read per-source retry lists from merged reports.",
        "InterProScan JSON or XML (.gz) / InterPro or architecture ZIP / TSV (id, entry, type, name)",
        "ZIP (families, members, proteins, optional genes and matrices)",
        field(
            "entry-list",
            "条目类型表 entry.list（用于原始扫描表或注释 ZIP）",
            "InterPro entry.list for raw scan TSV or report ZIP",
            "",
            kind="file",
        ),
        field(
            "gene-map",
            "蛋白到基因对应表（id、gene，可选）",
            "Optional protein-to-gene TSV (id, gene)",
            "",
            kind="file",
        ),
        flag(
            "report-genes",
            "按报告区分同名基因（多报告 ZIP，对应表使用 report、original_id、gene）",
            "Scope genes by report (batch ZIP and report, original_id, gene map)",
        ),
        field(
            "family-list",
            "家族清单（每行一个 IPR 编号）",
            "Family list (one IPR accession per line)",
            "",
            kind="file",
        ),
        flag(
            "require-all",
            "同一蛋白须具有全部指定家族",
            "Require all listed families on the same protein",
        ),
        flag(
            "matrix",
            "输出家族矩阵和筛选依据（多报告另附分组计数）",
            "Export family matrices and selection evidence",
        ),
        field(
            "family",
            "仅保留指定家族（IPR 编号，可选）",
            "Optional InterPro family accession",
            "",
        ),
    ),
    "plant-landmarks": tool(
        "植物染色体地标",
        "Plant chromosome landmarks",
        "定位植物染色体重复候选区，支持滑窗密度图、N 缺口与两端信号复核。不能确认着丝粒功能或组装完整性。",
        "Review candidate plant satellite arrays, sliding windows, N runs and optional terminal signals. Evidence only.",
        "Plant FASTA / FASTA.GZ",
        "ZIP (overview, candidates, optional ends and sliding window evidence)",
        flag(
            "sliding",
            "滑窗扫描与密度图（仅完整窗口）",
            "Sliding window scan and density plot (full windows only)",
        ),
        field("scan-window", "滑窗长度 bp", "Window length in bp", 5000, kind="int"),
        field("scan-step", "滑窗步长 bp", "Step in bp", 1000, kind="int"),
        field("min-period", "滑窗最短周期 bp", "Minimum period in bp", 100, kind="int"),
        field("max-period", "滑窗最长周期 bp", "Maximum period in bp", 200, kind="int"),
        field(
            "min-array",
            "滑窗候选最短跨度 bp",
            "Minimum array span in bp",
            100000,
            kind="int",
        ),
        flag(
            "ends",
            "同时检查两端的植物端粒信号",
            "Check plant telomere signals at both ends",
        ),
    ),
    "relative-expression": tool(
        "相对表达量与标准曲线统计",
        "Relative expression and standard curves",
        "relative 对比已归一化的 ΔCt 与参照组。curve 使用已有 quantity，log-curve 使用 log10_quantity，按指标拟合 Ct，导出效率、残差和图。",
        "Compare normalized delta Ct to a reference group or fit Ct by metric using quantity (curve) or log10_quantity (log-curve). Export efficiency, residuals and plots.",
        "TSV (sample, group, metric, delta_ct) / TSV (metric, quantity or log10_quantity, ct)",
        "ZIP (samples.tsv, groups.tsv) / ZIP (curves.tsv, observations.tsv, curves.svg)",
        field(
            "mode",
            "统计模式",
            "Mode",
            "relative",
            choices=("relative", "curve", "log-curve"),
        ),
        field(
            "reference",
            "参照组（仅 relative 必填）",
            "Reference group (relative only)",
            "",
        ),
    ),
    "abif-quality": tool(
        "Sanger 质量检查",
        "Sanger quality check",
        "仪器质检对照可自动汇总待复核原因、证据不足和判定分歧，保留原始结论。可对照仪器记录的连续读长、Q20 数量、信号评分和原有判定，单独核对 Q20 数量。单文件复核可直接对 AB1、ABI、QUAL 及其 gzip 文件应用批量规则、绘制热图并生成可重开的报告。支持按记录拆分多样本 QUAL 或 QUAL.GZ，按顺序编号，不导出标题。混合 ZIP 也可逐条拆分 QUAL 和 QUAL.GZ，AB1、ABI 及其 gzip 文件仍按文件计。检查 AB1、ABI、单记录 Phred QUAL 或混合 ZIP（QUAL 仅含质量分，混合批次查看信号或版本需允许部分结果），输出逐位质量、Q20/Q30 统计和质量图，可选四通道图和逐通道统计，查看全零、恒定信号与最长连续相同区间。批量报告可按达标率和连续达标区间标记待复核项、隐藏文件名，并可保留部分结果。支持按位置分段统计质量分位数、达标率和样本覆盖。可按相同峰位对照两组质量分，也可在热图中逐文件比较分段质量。可用已有 OGGI 批量质量报告重算并核对复核变化。可合并两份存档并按统一标准比较批次。",
        "Prioritize files for review and identify disagreements without changing original decisions. Compare recorded instrument metrics and flags with a separate Q20 count. Inspect ABIF or Phred QUAL (including gzip) or a mixed ZIP. Single review applies batch rules and produces a reusable report from one file. Optionally split multi-record QUAL or QUAL.GZ files, individually or within a mixed ZIP, into numbered samples without exporting titles. QUAL has scores only. Allow partial results for mixed trace or revision reports. Compare quality profiles and contiguous runs across files, with optional review thresholds, partial results, filename masking and per-position quality distributions. Compare quality scores by exact peak position or inspect a per-file quality heatmap. Recheck an OGGI batch report and compare decisions. Merge two archived reports under common review rules.",
        "AB1 / ABI / QUAL (.gz) / ZIP / OGGI quality ZIP",
        "ZIP (TSV + SVG, optional HTML)",
        field("qc-bands", "仪器分级复核（需仪器质检，例 qv20:10:20,crl:5:15,trace:8:12）", "Instrument QC bands (metric:check:pass, comma-separated)", ""),
        flag("instrument-qc", "仪器质检对照（原始 AB1、ABI 或混合 ZIP）", "Instrument QC comparison (original AB1, ABI or mixed ZIP)"),
        flag("single-review", "单文件复核（AB1、ABI、QUAL 或其 gzip 文件，生成可重开报告）", "Review a single AB1, ABI or QUAL file (including gzip) as a reusable report"),
        flag("qual-batch", "按 QUAL 记录分样本（独立文件或混合 ZIP，支持 QUAL.GZ）", "One sample per QUAL record (QUAL or QUAL.GZ, standalone or in mixed ZIP)"),
        flag(
            "recheck-report",
            "重新复核 OGGI 批量质量报告 ZIP（仅质量分）",
            "Recheck an OGGI batch report ZIP (quality scores only)",
        ),
        field(
            "merge-quality",
            "第二份质量报告 ZIP（配合重新复核，按批次比较）",
            "Second quality report ZIP (compare batches with --recheck-report)",
            "",
            kind="file",
        ),
        flag(
            "traces",
            "交互四通道信号图与通道统计",
            "Include interactive four-channel trace viewer",
        ),
        flag(
            "compare-revisions",
            "按峰位对照 PCON1 与 PCON2 质量分",
            "Compare PCON1 and PCON2 by exact peak position",
        ),
        field(
            "quality-cutoff",
            "达标最低 Q 值（批量或双组对照）",
            "Minimum Q (batch or revision comparison)",
            20,
            kind="int",
        ),
        field(
            "profile-width",
            "分段质量图每段位置数（批量，0 关闭）",
            "Positions per quality profile bin (batch, 0 disables)",
            0,
            kind="int",
        ),
        flag(
            "quality-grid",
            "逐样本质量热图（需设置分段位置数）",
            "Per-sample quality heatmap (requires positive profile width)",
        ),
        flag("hide-names", "隐藏文件名或记录编号标签（批量）", "Hide filenames (batch only)"),
        field(
            "review-min-percent",
            "最低达标百分比（批量，0 不检查）",
            "Minimum passing percent (batch, 0 disables)",
            0,
            kind="int",
        ),
        field(
            "review-min-run",
            "最短连续达标长度（批量，0 不检查）",
            "Minimum contiguous run (batch, 0 disables)",
            0,
            kind="int",
        ),
        flag(
            "allow-partial",
            "保留可读取的质量报告并列出异常（批量）",
            "Keep readable quality records and list errors (batch only)",
        ),
    ),
    "ena-transfer": tool(
        "ENA 批量传输",
        "ENA Aspera batch",
        "通过 OGGI_ENA_AUTH 指定本机 ENA 认证文件，工作流不保存该路径。可另附 MD5 清单，按完整路径或唯一文件名逐项核对。可用 public 清单同时处理 ENA 的 vol1 和 databases/ena 两个公开目录。按运行编号查询或离线筛选 ENA 清单，可展开研究、样本和实验编号，核对路径、大小和 MD5。支持导入 Aspera Connect 等客户端的下载文件 ZIP，按原清单核验。可只做离线逐文件核验，列出缺失与损坏项，不复制下载内容。可复用已校验的 ZIP、合并重试结果、保留成功项并导出重试清单。查询与文件下载分别开启。完整缓存无需传输认证，可显式启用 HTTPS 回退并校验大小和 MD5。FASP 管理连接中止或超时需单独开启会话回退。回退表的 ssh_auth 列单独记录本次 SSH 认证结果。可选逐文件测速；续传须从第一次下载开启，同一用户重跑原清单，断点存于本机缓存。",
        "Use OGGI_ENA_AUTH to specify a local ENA key outside workflows. Optionally match a separate MD5 list by full path or unique filename. Use public lists for both vol1 and databases/ena. Resolve ENA run, study, sample and experiment IDs online or from a catalog. Plan ENA transfers or retrieve via Aspera or HTTPS. Import and verify an external downloads ZIP against the source table. Audit offline without copying payloads and list missing or damaged files. Merge verified retry archives, reuse files and optionally keep successful downloads with a retry list. Fully cached transfers need no credentials. Stop Aspera on authentication failure. Optionally switch to HTTPS with mandatory size and MD5 checks. See ssh_auth in fallback.tsv for per-attempt SSH status. Enable resume from the first transfer and rerun with matching metadata on the same machine. Optional per-file timing includes retries.",
        "TXT (accessions or paths) / ENA TSV (fastq, sra, submitted, public)",
        "ZIP (manifest.tsv and optional files)",
        flag(
            "resolve-runs",
            "联网查询编号（仅元数据，TXT 每行一个编号）",
            "Look up ENA IDs online (metadata only, one ID per line)",
        ),
        flag(
            "expand-accessions",
            "展开研究、样本和实验编号（选择联网查询或离线目录）",
            "Expand studies, samples and experiments (choose online or local catalog)",
        ),
        field(
            "md5-list",
            "独立 MD5 清单（GNU 或 BSD，须覆盖全部所选文件）",
            "Separate MD5 list (GNU or BSD, all selected files)",
            "",
            kind="file",
        ),
        field(
            "run-catalog",
            "离线运行目录 TSV（联网查询仅补缺项）",
            "Local run catalog TSV (online lookup fills gaps only)",
            "",
            kind="file",
        ),
        field(
            "protocol", "传输协议", "Protocol", "aspera", choices=("aspera", "https")
        ),
        field(
            "file-group",
            "ENA 文件类别（两种公开目录混用选 public）",
            "ENA file group (choose public for both archive roots)",
            "fastq",
            choices=("fastq", "sra", "submitted", "public"),
        ),
        field(
            "timeout-seconds",
            "每个文件传输时限（秒，0 不限）",
            "Per-file timeout in seconds (0 for unlimited)",
            0,
            kind="int",
        ),
        field(
            "reuse",
            "复用旧结果 ZIP（需原表大小和 MD5）",
            "Previous ZIP (requires source sizes and MD5)",
            "",
            kind="file",
        ),
        field(
            "import-downloads",
            "已下载文件 ZIP（原表须含大小和 MD5，不能同时指定旧结果）",
            "Downloaded files ZIP (requires sizes and MD5, replaces --reuse)",
            "",
            kind="file",
        ),
        flag(
            "audit-downloads",
            "仅离线核验下载 ZIP，输出差异与重试清单",
            "Audit downloads ZIP offline without copying files",
        ),
        field(
            "reuse-retry",
            "合并重试结果 ZIP（需旧结果及完整原表）",
            "Merge retry ZIP (requires previous ZIP and complete original table)",
            "",
            kind="file",
        ),
        flag(
            "keep-completed",
            "部分失败时保留成功项及重试清单",
            "Keep completed files and retry list on partial failure",
        ),
        field(
            "rate-mbps",
            "Aspera 目标速率（Mbps，0 使用默认值）",
            "Aspera target rate (Mbps, 0 for default)",
            0,
            kind="int",
        ),
        flag(
            "https-fallback",
            "Aspera 客户端或认证不可用时改用 HTTPS（需大小和 MD5）",
            "Switch to HTTPS if Aspera client or authentication unavailable (requires size and MD5)",
        ),
        flag(
            "fasp-resume",
            "保留本机断点并续传（需显式接收、大小和 MD5，不可回退）",
            "Keep local checkpoints and resume (requires explicit receive, size and MD5, no fallback)",
        ),
        flag(
            "transfer-stats",
            "逐文件记录耗时、有效速率和续传证据（包含连接、重试与校验）",
            "Report per-file timing, goodput and resume evidence including setup, retries and verification",
        ),
        flag(
            "fasp-recv",
            "显式 FASP 接收模式（UDP 33001，禁止 ascp 内部 HTTP 回退）",
            "Explicit FASP receive mode (UDP 33001, disable ascp HTTP fallback)",
        ),
        flag(
            "retry-fasp-74",
            "仅远端管理连接错误 74 时等待 2 秒重试一次（共用单文件 FASP 时限）",
            "Retry peer FASP management error 74 once after 2 seconds within the file's FASP timeout",
        ),
        flag(
            "session-fallback",
            "会话被远端中止或超时也切换（需同时启用 HTTPS 回退）",
            "Also switch on FASP management socket failure or timeout (requires HTTPS fallback)",
        ),
        flag("fetch", "联网获取公开文件", "Fetch public files"),
    ),
    "collinearity-table": tool(
        "共线区块汇总",
        "Collinearity blocks",
        "汇总已有共线报告。提供位置表后可从十二列表或 DIAMOND 蛋白比对计算共线区块，输出报告、汇总和交互图。",
        "Summarize an existing report or supply positions to run MCScanX on hits or DIAMOND protein comparisons.",
        "COLLINEARITY / (hits or protein FASTA) + positions",
        "TSV / ZIP",
        *DIAMOND_FIELDS,
        field(
            "positions",
            "位置表（默认 BED4，提供时计算区块）",
            "Positions (BED4, enables MCScanX)",
            "",
            kind="file",
        ),
        flag(
            "id-second",
            "旧式位置表（染色体、ID、起点、终点，起点从 1 开始）",
            "Legacy positions (chr, ID, start, end, 1-based inclusive)",
        ),
    ),
    "motif-crosswalk": tool(
        "植物 TF 注释对应表",
        "Plant TF motif annotation crosswalk",
        "按已有 source、target 对应表关联 MEME 库，保留原始记录，列出多重对应和未命中项。可选旧表，按来源与目标核对增删。可导入旧版注释库，区分对应表与库版本变化。不推断同源关系或结合活性。",
        "Join an existing source/target table to a MEME catalog. Preserve original entries and report ambiguous and missing IDs. Optionally compare previous pairs by target and isolate catalog revisions using a previous MEME catalog. No homology or binding predictions.",
        "TSV (source, target) + MEME (.gz)",
        "ZIP",
        field("catalog", "MEME 注释库", "MEME catalog", kind="file"),
        field("previous-catalog", "旧版注释库（可选，MEME 或 gzip）", "Previous MEME catalog (optional, gzip accepted)", "", kind="file"),
        field(
            "key",
            "来源列对应的标识",
            "Match source against",
            "alternate",
            choices=("alternate", "motif"),
        ),
        field(
            "other",
            "旧版对应表（可选，source、target）",
            "Previous pairs (optional, source and target)",
            "",
            kind="file",
        ),
    ),
    "ranbow-eval": tool(
        "Ranbow 评估结果合并",
        "Ranbow evaluation collector",
        "合并已有评估分片，核对候选得分及选中行，按分片统计匹配与不匹配次数。可对照两份评估，汇总差异并按标识核对选中记录。分片变化时可按重复标识分组比较出现次数。可重开合并包，核验分片归属并对照各分片的汇总变化。",
        "Collect existing Ranbow evaluation shards, audit selected scores and compare two evaluations by identifier. Group repeated IDs across reordered shards and compare multiplicities. Reopen merged reports and compare validated per-shard totals.",
        "ranbow.single.eval / result.sing / ZIP",
        "ZIP",
        field(
            "other",
            "第二份评估（可选）",
            "Second evaluation (optional)",
            "",
            kind="file",
        ),
        flag(
            "by-shard",
            "按分片号和标识匹配（分片 ZIP 或保留分片的合并包）",
            "Match by processor and ID (shard or merged report ZIPs)",
        ),
        flag(
            "group-ids",
            "按重复标识分组比较（需要第二份评估，忽略分片）",
            "Compare repeated IDs by multiplicity across shards (requires second evaluation)",
        ),
        flag(
            "summary-only",
            "仅对照汇总（需要第二份评估）",
            "Compare totals only (requires second evaluation)",
        ),
    ),
    "gfa-view": tool(
        "HiMT 组装图查看器",
        "HiMT assembly graph viewer",
        "双图比较记录 PAF 数据行摘要和筛选阈值，供差异报告核验。浏览 GFA1 和 GFA2 分段与连接，查看 GFA2 边坐标、间隙、分组与片段记录，或查看 FASTA、FAI 长度分布。提供参考文件和已有 PAF 可进行双图比较，支持混合格式。可选路径检查，按方向核对已有路径、游走与跳跃，列出缺失或不一致的连接，检查包含记录的引用和起点。可按无向连接标记割点、桥边并统计各分量独立环数。",
        "Save PAF record digests and selection thresholds for report reuse. View GFA1 or GFA2 graphs, inspect edge intervals, gaps, groups and fragment metadata, or view FASTA/FAI lengths and compare any two inputs using existing PAF alignments. Optionally inspect paths, walks and jumps for missing or inconsistent connections and check containment references and start positions. Highlight articulation points and bridges and count independent cycles in the undirected multigraph.",
        "GFA1 / GFA2 / FASTA / FAI (optional gzip) [+ reference and PAF]",
        "ZIP",
        flag("topology", "标出割点和桥边，统计独立环数（GFA）", "Audit undirected GFA articulation points, bridges and cycle rank"),
        flag("paths", "检查 GFA 路径、游走、跳跃与包含记录或 GFA2 分组引用", "Review GFA paths, walks, jumps and containments or GFA2 group references"),
        field(
            "reference",
            "参考文件（GFA1、GFA2、FASTA 或 FAI）",
            "Reference GFA1, GFA2, FASTA or FAI",
            "",
            kind="file",
        ),
        field(
            "alignments",
            "已有 PAF（查询图到参考图）",
            "Existing query-to-reference PAF",
            "",
            kind="file",
        ),
        field(
            "min-block", "比对最短列数", "Minimum alignment block length", 1, kind="int"
        ),
        field(
            "min-identity",
            "最低匹配比例（0 至 1）",
            "Minimum match fraction (0 to 1)",
            0.0,
            kind="float",
        ),
        field(
            "min-mapq",
            "最低映射质量（0 保留未知）",
            "Minimum MAPQ (0 keeps unknown)",
            0,
            kind="int",
        ),
    ),
    "coords-summary": tool(
        "MUMmer 比较与坐标概览",
        "MUMmer comparison and coordinate overview",
        "默认汇总 show-coords 表。提供第二份 FASTA 时调用 MUMmer，输出坐标、分段覆盖及交互图。",
        "Summarize a show-coords table or compare two local FASTA assemblies using MUMmer and export an interactive ZIP.",
        "TSV (show-coords) / FASTA pair",
        "TSV / ZIP",
        field(
            "other",
            "第二份 FASTA（提供时计算）",
            "Second FASTA (enables comparison)",
            "",
            kind="file",
        ),
        field("threads", "MUMmer 线程数", "MUMmer threads", 1, kind="int"),
    ),
    "lens-compare": tool(
        "WGDI 比较与排名点图",
        "WGDI comparison and ranked dot plot",
        "可筛选双侧跨区段区块并导出两份长度表，或统计已有断点两侧记录和不重叠区块数。可按左侧和顶部祖先区段给已有区块分类，按同色或同类筛选。可独立读取五列祖先区段表绘制核型图。可从对应矩阵绘制环形图，按区段叠加连线。支持独立连线矩阵、纯连线图和自定义内圈半径与环宽。比较两份 lens，或添加 blockinfo 绘制 Ks 图。提供已有十二列命中表后，使用两份 wgdi-export ZIP 或 lens 和对应 GFF 绘制排名点图，可按全基因组或染色体对分组计算正反向共线区块，支持左侧与顶部祖先区段色带，可导出区块统计表、筛选区块对应关系并关联已有 Ks 数值绘图。可计算三组 Ks 密度曲线，也可单独导入 blockinfo 表绘制直方图并拟合单高斯曲线或 2–6 个高斯分量，导出各分量和 ksfit CSV。支持用 WGDI ksfit CSV、拟合报告或叠加图 ZIP 比较多组 Ks 曲线，可交互切换分量并导出区间面积。可从区块生成对应矩阵，或导入已有矩阵计算滑窗保留率和多倍性指数。",
        "Filter shared segment boundaries or count records around supplied breakpoints. Classify existing blocks using left and top ancestral tracks, optionally matching color or class. Draw circos rings from alignment CSV with optional regional links, separate link matrices, chord-only plots and adjustable radius and ring width. Plot a standalone karyotype from five-column ancestral segments. Reopen WGDI ksfit, fit or overlay reports, inspect components and export interval areas. Fit 1–6 Gaussian components or plot a histogram directly from blockinfo CSV. Compare lens tables, plot Ks from blockinfo, or rank existing tabular hits using two wgdi-export ZIPs or paired lens and GFF files. Optionally chain hits by genome or chromosome pair into collinear blocks and overlay ancestral segments. Export blockinfo, filter block correspondence and plot supplied pairwise Ks values and estimate three Ks density curves. Build an alignment matrix from blocks or use one reference and a saved matrix for retention and P-index.",
        "ancestor TSV or lens / wgdi-export ZIP × 2 or reference + alignment CSV or blockinfo CSV or ksfit CSV / fit summary TSV / ZIP",
        "TSV / ZIP",
        flag("circos", "绘制环形图（需已有对应矩阵）", "Circos plot from alignment CSV"),
        field("circle-links", "独立连线矩阵（无表头 CSV，需连线区段）", "Separate link CSV (no header, requires regions)", "", kind="file"),
        field("circle-radius", "环形图内圈半径", "Circos inner radius", 0.2, kind="float"),
        field("ring-width", "环形图轨道宽度", "Circos ring width", 0.015, kind="float"),
        field("circle-gap", "环形图分段间距（弧度）", "Circos angular gap (radians)", 0.05, kind="float"),
        field("circle-regions", "环形图连线区段（可选，染色体、起止序号、颜色）", "Optional link regions (chromosome, first order, last order, color)", "", kind="file"),
        field("fusion-mode", "已有区块断点统计（shared 双侧筛选，counts 断点计数）", "Existing block tables (shared spans or breakpoint counts)", "off", choices=("off", "shared", "counts")),
        field("fusion-length", "双侧筛选最小跨段长度", "Minimum break length on both axes", 20, kind="int"),
        field("fusion-side", "断点每侧最少记录数", "Minimum records on each side", 5, kind="int"),
        field("fusion-density", "断点计数最低 density2", "Minimum density2 for counts", 0.3, kind="float"),
        flag("classify-blocks", "区块分类（输入 blockinfo CSV，需左侧和顶部祖先区段）", "Classify blockinfo CSV with both ancestral tracks"),
        field("class-columns", "分类列名（逗号分隔）", "Class columns (comma-separated)", "class1,class2"),
        flag("same-protochromosome", "分类时仅保留同色区块", "Keep matching colors in classification"),
        flag("same-subgenome", "分类时仅保留同类区块", "Keep matching classes in classification"),
        flag("karyotype", "独立绘制核型图（五列 TSV，无表头）", "Standalone karyotype (five-column TSV, no header)"),
        field("karyotype-width", "核型图柱宽（大于 0，最大 1）", "Karyotype bar width (0 < width ≤ 1)", 0.5, kind="float"),
        field("peak-fit", "独立模式（直方图、高斯拟合或曲线叠加）", "Histogram, Gaussian fit or curve overlay", "off", choices=("off", "histogram", "gaussian", "figure")),
        field("figure-title", "叠加图标题", "Curve overlay title", ""),
        flag("no-shadow", "叠加图只画曲线", "Hide shaded areas in overlay"),
        field("fit-series", "拟合数据列（中位数、均值或全部配对）", "Block median, reported mean or all pairs", "median", choices=("median", "average", "total")),
        field("fit-components", "高斯分量数（1–6，仅 gaussian）", "Gaussian components (1–6, gaussian only)", 1, kind="int"),
        field("fit-config", "WGDI [peaksfit] 配置文件（直方图或高斯模式）", "WGDI [peaksfit] settings (histogram or Gaussian)", "", kind="file"),
        field("fit-bins", "直方图组数与拟合网格点数", "Histogram bins and fit grid size", 200, kind="int"),
        field(
            "other",
            "第二份 lens、WGDI ZIP 或叠加图的可选第二份报告",
            "Second lens, WGDI ZIP or optional second overlay report",
            "",
            kind="file",
        ),
        flag(
            "make-alignment",
            "由区块生成对应矩阵、保留率和指数",
            "Build alignment, retention and P-index from blocks",
        ),
        field("alignment-class", "矩阵分组列名", "Alignment grouping column", "class1"),
        field(
            "alignment-low",
            "矩阵配对 Ks 下限（含）",
            "Minimum alignment Ks",
            -1.0,
            kind="float",
        ),
        field(
            "alignment-high",
            "矩阵配对 Ks 上限（含）",
            "Maximum alignment Ks",
            3.0,
            kind="float",
        ),
        flag(
            "reverse-blocks",
            "交换导入区块的两轴（仅生成矩阵）",
            "Swap imported block axes for alignment",
        ),
        field(
            "alignment",
            "已有 WGDI 对应矩阵（无表头 CSV，第一列为参考 ID）",
            "WGDI alignment CSV (no header, reference ID first)",
            "",
            kind="file",
        ),
        field(
            "retain-step",
            "保留率滑窗半宽",
            "Retention window half-width",
            50,
            kind="int",
        ),
        field(
            "index-gap",
            "多倍性指数窗口半宽",
            "P-index window half-width",
            50,
            kind="int",
        ),
        field(
            "index-retention",
            "指数窗口最低保留率",
            "Minimum retention for P-index",
            0.05,
            kind="float",
        ),
        field(
            "index-diff",
            "指数差异阈值",
            "P-index difference cutoff",
            0.05,
            kind="float",
        ),
        flag(
            "include-neutral",
            "指数分母计入无差异窗口",
            "Include neutral windows in P-index denominator",
        ),
        field(
            "hits",
            "已有十二列命中表（启用排名点图）",
            "Existing 12-column hits (ranked plot)",
            "",
            kind="file",
        ),
        field(
            "ancestor-left",
            "左侧祖先区段（A，五列 TSV）",
            "Left ancestral segments (A, five-column TSV)",
            "",
            kind="file",
        ),
        field(
            "ancestor-top",
            "顶部祖先区段（B，五列 TSV）",
            "Top ancestral segments (B, five-column TSV)",
            "",
            kind="file",
        ),
        flag(
            "ks-peaks",
            "Ks 密度曲线（区块中位数、均值及全部点对）",
            "Ks density curves (block medians, means and all pairs)",
        ),
        field(
            "peak-length",
            "密度曲线区块长度下限（不含）",
            "Exclusive density block length cutoff",
            3,
            kind="int",
        ),
        field(
            "peak-start", "密度曲线横轴起点", "Density axis start", 0.0, kind="float"
        ),
        field("peak-end", "密度曲线横轴终点", "Density axis end", 3.0, kind="float"),
        flag(
            "correspondence",
            "筛选区块对应关系（已有或新生成的区块表）",
            "Filter block correspondence from imported or generated blockinfo",
        ),
        field(
            "corr-min",
            "对应区块最少锚点",
            "Minimum block size for correspondence",
            5,
            kind="int",
        ),
        field(
            "corr-p",
            "对应区块 P 值上限（含）",
            "Inclusive correspondence P limit",
            0.2,
            kind="float",
        ),
        field("tandem-max", "串联比例上限", "Maximum tandem ratio", 0.5, kind="float"),
        flag(
            "exclude-tandem",
            "排除同名染色体的邻近区块",
            "Exclude nearby same-chromosome blocks",
        ),
        field(
            "tandem-distance",
            "邻近端点距离（含）",
            "Inclusive tandem distance",
            200,
            kind="int",
        ),
        field(
            "homo-index",
            "同源分数列序号（1 至 5）",
            "Homology column index (1 to 5)",
            1,
            kind="int",
        ),
        field("homo-low", "同源分数下限", "Minimum homology", -1.0, kind="float"),
        field("homo-high", "同源分数上限", "Maximum homology", 1.0, kind="float"),
        field(
            "ks-low",
            "对应筛选 Ks 或密度区块中位数下限（-1 含缺失）",
            "Correspondence Ks floor (-1 includes missing)",
            -1.0,
            kind="float",
        ),
        field(
            "ks-high",
            "对应筛选 Ks 或密度区块中位数上限",
            "Correspondence Ks ceiling",
            3.0,
            kind="float",
        ),
        field(
            "ks-hit",
            "范围内 Ks 最低比例",
            "Minimum fraction of Ks in range",
            0.5,
            kind="float",
        ),
        flag(
            "block-info",
            "导出区块统计表（需启用共线区块）",
            "Export blockinfo (requires chain blocks)",
        ),
        field(
            "pair-ks",
            "已有配对 Ks 表（需区块统计表）",
            "Pairwise Ks TSV (requires blockinfo)",
            "",
            kind="file",
        ),
        field("ks-column", "配对 Ks 列名", "Pairwise Ks column", "ks_NG86"),
        field(
            "info-repeat",
            "区块统计每查询保留数",
            "Hits per query for blockinfo",
            20,
            kind="int",
        ),
        field(
            "comparison",
            "区块计分范围（需启用共线区块）",
            "Chain grading scope (requires chain blocks)",
            "genomes",
            choices=("genomes", "chromosomes"),
        ),
        flag(
            "stable-chains",
            "区块同分时保留坐标顺序（需启用共线区块）",
            "Stable coordinate order for tied chain scores",
        ),
        flag(
            "chain-blocks",
            "按顺序计算共线区块（需命中表）",
            "Infer collinear blocks from ordered hits",
        ),
        field(
            "chain-gap",
            "区块最大间距（不含）",
            "Exclusive maximum order distance",
            25,
            kind="int",
        ),
        field("chain-min", "区块最少锚点", "Minimum anchors per block", 5, kind="int"),
        field(
            "chain-p",
            "区块估计 P 值上限",
            "Maximum estimated block P-value",
            1.0,
            kind="float",
        ),
        field(
            "gff-a",
            "第一份 WGDI GFF（使用 ZIP 时留空）",
            "First WGDI GFF (omit for ZIP)",
            "",
            kind="file",
        ),
        field(
            "gff-b",
            "第二份 WGDI GFF（使用 ZIP 时留空）",
            "Second WGDI GFF (omit for ZIP)",
            "",
            kind="file",
        ),
        field(
            "position",
            "排名图或环形图坐标",
            "Ranked plot or circos coordinate",
            "order",
            choices=("order", "end"),
        ),
        field(
            "score",
            "最低比特分（含）",
            "Minimum bit score (inclusive)",
            100,
            kind="int",
        ),
        field(
            "evalue",
            "E 值上限（不含）",
            "E-value limit (exclusive)",
            1e-5,
            kind="float",
        ),
        field("multiple", "每组红色点数量", "Top ranks in red", 1, kind="int"),
        field(
            "repeat-number", "每组最多保留", "Maximum ranks per query", 10, kind="int"
        ),
        flag("blast-reverse", "交换命中表前两列", "Swap query and subject columns"),
        field(
            "blocks",
            "已有 blockinfo.csv（可选）",
            "Existing blockinfo.csv (optional)",
            "",
            kind="file",
        ),
        field("min-pairs", "区块最少点对数", "Minimum pairs per block", 1, kind="int"),
        field("max-p", "P 值上限（不含）", "Exclusive P limit", 0.01, kind="float"),
        field("max-ks", "Ks 上限（含）", "Inclusive Ks limit", 3.0, kind="float"),
    ),
    "coding-summary": tool(
        "CPC2 编码潜能与分类概览",
        "CPC2 coding potential and classification report",
        "默认汇总已有八列或九列 CPC2 表。勾选预测时读取转录本 FASTA，调用 CPC2，导出逐条分类和分类汇总。",
        "Summarize an eight- or nine-column CPC2 table or run CPC2 on transcript FASTA to export classifications and a summary.",
        "CPC2 TXT / transcript FASTA (.gz)",
        "TSV / ZIP",
        flag("predict", "从 FASTA 预测（输出 ZIP）", "Predict from FASTA (ZIP output)"),
        flag(
            "reverse",
            "同时检查反向链（仅预测）",
            "Also check reverse strand (prediction only)",
        ),
        flag(
            "orf-start",
            "保留 CPC2 起点列（仅预测）",
            "Include CPC2 ORF_Start column (prediction only)",
        ),
    ),
    "delta-view": tool(
        "QTLseqr 结果与分组差值图",
        "QTLseqr results and grouped differences",
        "delta 绘制三列差值图。smooth 支持逐点平滑或网格插值。simulate 模拟置信界，qtlseq 按已有置信界汇总，estimate 估计 G′ 显著性，gprime 读取已有统计表。",
        "Plot differences, smooth grouped values or counts at each position, simulate confidence bounds, estimate G-prime significance or summarize QTLseqr statistics.",
        "TSV (chrom, position, delta) / QTLseqr TSV",
        "SVG / ZIP",
        field(
            "mode",
            "报告类型",
            "Report type",
            "delta",
            choices=("delta", "qtlseq", "gprime", "smooth", "estimate", "simulate"),
        ),
        field(
            "window-bp",
            "平滑半径 bp（0 表示 simulate 用 1000000，smooth 和 estimate 用 2000000，qtlseq 沿用原表）",
            "Smoothing radius in bp (0 uses 1000000 for simulate, 2000000 for smooth and estimate, precomputed values for qtlseq)",
            0,
            kind="int",
        ),
        flag(
            "counts",
            "从 AD_REF、AD_ALT 两组计数计算差值和 G（.LOW、.HIGH）",
            "Calculate delta and G from AD_REF and AD_ALT counts (.LOW, .HIGH)",
        ),
        flag(
            "interpolate",
            "网格插值（固定半径，按 locfit 默认切分规则）",
            "Interpolate on a fixed-bandwidth grid (locfit default cut)",
        ),
        field(
            "interval",
            "置信水平百分数（qtlseq 或 simulate）",
            "Confidence level in percent (qtlseq or simulate)",
            99,
            kind="int",
        ),
        field(
            "outlier-filter",
            "估计模式的背景筛选",
            "Background filter for estimate",
            "deltaSNP",
            choices=("deltaSNP", "Hampel"),
        ),
        field(
            "filter-threshold",
            "背景差值绝对值上限（仅 deltaSNP）",
            "Absolute difference cutoff (deltaSNP only)",
            0.1,
            kind="float",
        ),
        field(
            "alpha", "Gprime 的 q 值上限", "Gprime q-value limit", 0.05, kind="float"
        ),
        field(
            "bulk-sizes",
            "模拟组大小（HIGH,LOW，等大可填一个整数）",
            "Simulation sizes (HIGH,LOW or one common size)",
            "",
        ),
        field(
            "population",
            "模拟群体类型",
            "Population for simulation",
            "F2",
            choices=("F2", "RIL"),
        ),
        field(
            "replications",
            "每个深度的模拟次数",
            "Replicates per depth",
            10000,
            kind="int",
        ),
        field(
            "min-index",
            "模拟时至少一组需达到的比例",
            "Minimum simulated fraction in either group",
            0.3,
            kind="float",
        ),
        field("seed", "模拟随机种子", "Simulation seed", 1, kind="int"),
    ),
}
MAPPERS = {
    "freebayes-call": tool(
        "FreeBayes 本地变异检测",
        "Local FreeBayes variant calling",
        "从本地 SAM 或 BAM 与参考 FASTA 生成 VCF。自动排序、建临时索引和核验参考。报告模式另附按序列统计。",
        "Call variants in local SAM or BAM against reference FASTA. Sort, index and validate locally. Optional ZIP includes counts by contig.",
        "SAM / BAM + FASTA (.gz)",
        "VCF / ZIP",
        field("reference", "本地参考 FASTA", "Local reference FASTA", kind="file"),
        flag("report", "VCF 和统计（ZIP）", "VCF and counts (ZIP)"),
    ),
    "bwa-map": tool(
        "BWA-MEM2 本地读段比对",
        "Local BWA-MEM2 mapping",
        "用 BWA-MEM2 为本地参考建临时索引，支持单端和双端读段。输出 SAM，报告模式附分端统计。",
        "Index a local reference with BWA-MEM2 and map single or paired reads to SAM or a ZIP with per-end statistics.",
        "FASTA / FASTQ (.gz) + reference FASTA (.gz)",
        "SAM / ZIP",
        field("reference", "本地参考 FASTA", "Local reference FASTA", kind="file"),
        field("mate", "另一端文件（可选）", "Mate file (optional)", "", kind="file"),
        field("format", "读段格式", "Read format", "fastq", choices=("fastq", "fasta")),
        field("threads", "线程数", "Threads", 1, kind="int"),
        flag("report", "输出 SAM 和统计（ZIP）", "SAM and statistics (ZIP)"),
    ),
}
TOOLS.update(
    MAPPERS
    | STATISTICS
    | VISUAL
    | FILES
    | LOCAL
    | REPORTS
    | TRANSFER
    | FORMATS
    | EXTRA
    | IMPORTS
)


# Optional tables share one switch across the desktop, CLI and Agent.
_REVIEW = {
    "ranbow-eval": ("分片得分（单份评估）", "Shard scores (single evaluation)", ()),
    "abif-quality": ("仪器判定交叉表", "Instrument agreement", ("instrument-qc",)),
    "interpro-table": ("报告两两重合（2–128 份）", "Entry overlap (2–128 reports)", ("architecture", "report-batch", "entry-matrix")),
    "family-members": ("各报告入选率", "Selection rates by report", ()),
    "set-similarity": ("组间计数离散度", "Count dispersion", ("copy-counts", "cluster-sets")),
    "lens-compare": ("区间分位数（直方图或高斯拟合）", "Quantiles (histogram or Gaussian)", ()),
    "motif-crosswalk": ("映射完整性", "Mapping completeness", ()),
    "fimo-summary": ("报告两两重合（2–128 份）", "Entry overlap (2–128 reports)", ("collection",)),
    "paf-differences": ("两轴区间重叠", "Span depth on both axes", ("report",)),
    "gfa-view": ("分量度数与长度", "Component degree and length", ("topology",)),
}
for _name, (_zh, _en, _needs) in _REVIEW.items():
    _suffix = " · " + " ".join("--" + k for k in _needs) if _needs else ""
    TOOLS[_name]["fields"].insert(-1, flag("review-details", "附加统计 · " + _zh + _suffix, "Review · " + _en + _suffix))
    TOOLS[_name]["purpose_zh"] += " 可在 ZIP 内附加" + _zh + "（TSV 和 HTML）。可对比筛选前后的缺失值、零值和范围。"
    TOOLS[_name]["purpose_en"] += " Optional ZIP review (TSV and HTML) — " + _en + ". Compare missing values, zeros and ranges before and after filtering."


TOOLS["abif-quality"]["purpose_zh"] += " 可用自定义阈值复核仪器三项指标，保留原判定。"
TOOLS["abif-quality"]["purpose_en"] += " Audit instrument metrics against user-supplied bands without replacing verdicts."
TOOLS["set-similarity"]["purpose_zh"] += " 已有比较 ZIP 可导出双向覆盖热图、矩阵和分组统计。"
TOOLS["set-similarity"]["purpose_en"] += " Export directional coverage heatmaps, matrices and summaries from existing reports."
TOOLS["lens-compare"]["purpose_zh"] += " 可导入 WGDI peaksfit 的数据列、分箱、范围和图幅设置，忽略配置中的输入输出路径。"
TOOLS["lens-compare"]["purpose_en"] += " Read WGDI peaksfit settings, ignoring embedded input and output paths."


_AUDIT = {
    "ranbow-eval": ("分片总数与并列率（单份评估）", "Shard totals and ties (single evaluation)", ()),
    "interpro-table": ("SMART / IPR 证据缺失", "SMART / IPR evidence gaps", ("architecture", "report-batch")),
    "family-members": ("家族成员与重复证据", "Family membership and evidence", ()),
    "motif-crosswalk": ("来源名称歧义", "Source name ambiguity", ()),
    "fimo-summary": ("缺失 q 值与同名记录", "Missing q values and repeated names", ("collection",)),
    "paf-differences": ("未知 MAPQ 和缺失标签", "Unavailable MAPQ and tags", ("report",)),
    "gfa-view": ("分量长度完整性", "Component length completeness", ("topology",)),
}
for _name, (_zh, _en, _needs) in _AUDIT.items():
    _suffix = " · " + " ".join("--" + k for k in _needs) if _needs else ""
    TOOLS[_name]["fields"].insert(-1, flag("report-audit", "报告核对 · " + _zh + _suffix, "Audit · " + _en + _suffix))
    TOOLS[_name]["purpose_zh"] += " 可另存报告核对表（" + _zh + "），含 TSV 和 HTML。"
    TOOLS[_name]["purpose_en"] += " Optional TSV and HTML audit — " + _en + "."


# These tools have separate CLI parsers. Share only their form metadata.
TABLE_FIELDS = {
    "excel-to-tab": [
        field("input", "工作簿", "Workbook", kind="file"),
        field("sheet", "工作表名（可选）", "Sheet (optional)", ""),
    ],
    "batch-sub": [
        field("input", "原始文本", "Source text", kind="file"),
        field("rules", "规则表", "Rules TSV", kind="file"),
        flag("preview", "仅导出每条规则的命中次数", "Export match counts only"),
    ],
    "table-join": [
        field("input", "左表", "Left TSV", kind="file"),
        field("right", "右表", "Right TSV", kind="file"),
        field("key", "关联列名", "Key column"),
        field(
            "backend", "执行引擎", "Backend", "python", choices=("auto", "rust", "python")
        ),
    ],
}
FORM_FIELDS = {name: spec["fields"] for name, spec in TOOLS.items()} | {
    name: [*fields, field("output", "新文件路径", "New output path")]
    for name, fields in TABLE_FIELDS.items()
}


def native_form_config(program):
    result = {}
    if program.startswith("#"):
        from .tbtools_map import search

        matches = search(program)
        if len(matches) != 1 or not matches[0]["command"]:
            raise ValueError("Unknown or unavailable TBtools row")
        row = matches[0]
        program = row["command"]
        result["origin"] = {"row": row["row"], "code": row["code"]}
        result["preset"] = row["preset"]
    if program not in FORM_FIELDS:
        raise ValueError("Choose a registered OGGI form command or #row")
    result["program"] = program
    result["form-schema"] = [
        {k: f[k] for k in ("key", "kind", "choices", "zh")}
        for f in FORM_FIELDS[program]
    ]
    return result


def parser(name):
    def register(sub):
        spec = TOOLS[name]
        p = sub.add_parser(
            name,
            help=spec["purpose_en"],
            description=spec["purpose_en"]
            + " Input: "
            + spec["input_en"]
            + ". Output: "
            + spec["output_en"]
            + ".",
        )
        for f in spec["fields"]:
            opts = {
                "help": f["en"].replace("%", "%%"),
                "default": f["default"],
                "required": f["default"] is None,
            }
            if f["default"] is not None and f["default"] != "" and f["kind"] != "bool":
                opts["help"] += " (default: %(default)s)"
            if f["kind"] == "bool":
                opts["action"] = "store_true"
            elif f["kind"] in ("int", "float"):
                opts["type"] = int if f["kind"] == "int" else float
            if f["choices"]:
                opts["choices"] = f["choices"]
            flags = ["--" + f["key"]]
            if f["key"] == "output":
                flags.append("-o")
            p.add_argument(*flags, **opts)
        p.set_defaults(func=run, utility=name)
        return p

    return register


def options(args):
    config = {
        f["key"]: getattr(args, f["key"].replace("-", "_"))
        for f in TOOLS[args.utility]["fields"]
    }
    if config.get("report-audit"):
        for key in _AUDIT[args.utility][2]:
            if not config.get(key):
                raise ValueError(f"--report-audit requires --{key}")
        if args.utility == "ranbow-eval" and config.get("other"):
            raise ValueError("--report-audit requires a single evaluation")
        if args.utility == "interpro-table" and config["evidence"] not in ("smart", "ipr"):
            raise ValueError("--report-audit requires --evidence smart or ipr")
    if config.get("qc-bands") and not config["instrument-qc"]:
        raise ValueError("--qc-bands requires --instrument-qc")
    if config.get("coverage-view") and not config.get("coverage-matrix"):
        raise ValueError("--coverage-view requires --coverage-matrix")
    if config.get("coverage-matrix") and not config["comparisons"]:
        raise ValueError("--coverage-matrix requires --comparisons")
    if config.get("fit-config"):
        if config["peak-fit"] not in ("histogram", "gaussian"):
            raise ValueError("--fit-config requires --peak-fit histogram or gaussian")
        if (args.fit_series, args.fit_bins, args.peak_start, args.peak_end) != ("median", 200, 0.0, 3.0):
            raise ValueError("Use --fit-config without separate series, bins or range overrides")
    if config.get("review-details"):
        for key in _REVIEW[args.utility][2]:
            if not config.get(key):
                raise ValueError(f"--review-details requires --{key}")
        if args.utility == "ranbow-eval" and config.get("other"):
            raise ValueError("--review-details requires a single evaluation")
        if args.utility == "lens-compare" and config["peak-fit"] not in ("histogram", "gaussian"):
            raise ValueError("--review-details requires --peak-fit histogram or gaussian")
    for key, low, high in (
        ("timeout-seconds", 0, 604800),
        ("min-abs", 0, 1),
        ("max-p", 0, 1),
        ("dpi", 36, 300),
        ("threshold", 0, 1),
        ("min-count", 0, 1e300),
        ("min-copies", 1, 4294967295),
        ("repeats", 0, 10000),
        ("power", 1, 100),
        ("effect", 0, 1e100),
        ("count", 1, 1000000),
        ("scale", 1, 32),
        ("threads", 0 if args.utility == "alignment-summary" else 1, 64),
        ("limit", 1, 100000),
        ("width", 1, 10**12),
        ("step", 1, 10**12),
    ):
        if key in config and not low <= config[key] <= high:
            raise ValueError(f"--{key} must be within {low}..{high}")
    if args.utility == "set-overlap" and args.min_copies != 1 and not args.copy_counts:
        raise ValueError("--min-copies requires --copy-counts")
    if config.get("r-profile", "standard") != "standard" and not (
        config.get("dynamic")
        or config.get("seurat")
        or config.get("deseq2")
        or config.get("batch", "off") != "off"
    ):
        raise ValueError(
            "--r-profile requires --dynamic, --seurat, --deseq2 or --batch"
        )
    if config.get("seed"):
        seed = str(config["seed"])
        if not seed.isascii() or not seed.isdecimal() or int(seed) >= 2**64:
            raise ValueError("Seed must be an unsigned 64-bit integer")
    if args.utility == "plant-landmarks":
        if not args.sliding and (
            args.scan_window,
            args.scan_step,
            args.min_period,
            args.max_period,
            args.min_array,
        ) != (5000, 1000, 100, 200, 100000):
            raise ValueError("Custom landmark parameters require --sliding")
        if not (
            1000 <= args.scan_window <= 100000
            and 1 <= args.scan_step <= args.scan_window <= args.min_array <= 10**9
            and args.scan_step * 50 >= args.scan_window
            and 8
            <= args.min_period
            <= args.max_period
            <= min(1000, args.scan_window // 2)
        ):
            raise ValueError(
                "Use 1000–100000 bp windows, step 2–100% of window, period 8–min(1000, half window), span between window and 1e9"
            )
    if args.utility == "count-contrast" and args.batch != "off" and args.deseq2:
        raise ValueError("Choose batch or two-group DESeq2, not both")
    if (
        args.utility == "genome-dotplot"
        and args.positions
        and str(args.input).lower().endswith(".zip")
    ):
        raise ValueError("ZIP points cannot be combined with --positions")
    if args.utility in ("tabular-hits", "genome-dotplot", "collinearity-table"):
        if not args.diamond and (args.threads != 1 or getattr(args, "reference", "")):
            raise ValueError("Reference and threads require --diamond")
        if args.diamond and args.utility != "tabular-hits" and not args.positions:
            raise ValueError("--diamond requires --positions for blocks")
    if args.utility == "genome-dotplot" and args.mcscanx and not args.positions:
        raise ValueError("--mcscanx requires --positions")
    if (
        args.utility in ("genome-dotplot", "collinearity-table")
        and args.id_second
        and not args.positions
    ):
        raise ValueError("--id-second requires --positions")
    if (
        args.utility == "genome-dotplot"
        and args.positions
        and (args.diagonal or args.label_col or (args.x_col, args.y_col) != ("x", "y"))
    ):
        raise ValueError(
            "Position file mode cannot use TSV column mappings or the identity line"
        )
    if args.utility == "tree-root" and bool(config["outgroup"]) == config["mad"]:
        raise ValueError("Choose exactly one of --mad and --outgroup")
    if args.utility == "relative-expression" and (args.mode == "relative") != bool(
        args.reference.strip()
    ):
        raise ValueError("--reference is required only for relative mode")
    suffix = Path(args.output).suffix.lower()
    allowed = {
        "barplot": (".svg",),
        "go-bubble": (".svg",),
        "batch-bubble": (".zip",),
        "cytoscape-export": (".zip",),
        "qr-code": (".png", ".svg"),
    }.get(args.utility)
    if args.utility not in WAVE2:
        kind = TOOLS[args.utility]["output_en"].split()[0]
        allowed = {"ZIP": (".zip",), "SVG": (".svg",), "HTML": (".html",)}.get(kind)
    if (
        args.utility
        in (
            "manhattan-plot",
            "genome-dotplot",
            "bubble-filter",
            "qpcr-summary",
            "interval-view",
        )
        and config["interactive"]
    ):
        allowed = (".html",)
    if args.utility in ("contrast-summary", "volcano-plot"):
        allowed = (
            (".html",)
            if args.interactive
            else ((".tsv",) if args.utility == "contrast-summary" else (".svg",))
        )
    if args.utility == "r-packages":
        modes = (args.runtime_report, args.snapshot, args.from_snapshot, args.scan_libraries)
        if sum(map(bool, modes)) > 1:
            raise ValueError("Select one R report mode")
        if args.tool_checks and not any(modes[1:]):
            raise ValueError("--tool-checks requires --snapshot, --from-snapshot or --scan-libraries")
        if args.baseline_snapshot and not any(modes[1:]):
            raise ValueError(
                "--baseline-snapshot requires --snapshot, --from-snapshot or --scan-libraries"
            )
        allowed = (".zip",) if any(modes) else (".tsv",)
    if args.utility == "volcano-plot" and args.compare:
        if args.interactive:
            raise ValueError("Comparison ZIP already includes interactive plots")
        allowed = (".zip",)
    if args.utility == "freebayes-call":
        if not str(args.input).lower().endswith((".sam", ".bam")):
            raise ValueError("Expected SAM or BAM")
        allowed = (".zip",) if args.report else (".vcf",)
    elif args.utility in MAPPERS:
        paths = [args.input, args.reference] + ([args.mate] if args.mate else [])
        if len({Path(x).resolve() for x in paths}) != len(paths):
            raise ValueError("Choose distinct read, mate and reference files")
        allowed = (".zip",) if args.report else (".sam",)
    if args.utility in ("paf-summary", "restore-gff"):
        if not args.reference and (args.threads != 1 or getattr(args, "gff", False)):
            raise ValueError("Miniprot options require --reference")
        if args.reference and args.utility == "paf-summary":
            allowed = (".gff3", ".gff") if args.gff else (".paf",)
    if args.utility == "restore-sam":
        if not args.reference and (
            args.mate or args.threads != 1 or args.format != "fastq"
        ):
            raise ValueError("HISAT2 read options require --reference")
        paths = [x for x in (args.input, args.regions, args.reference, args.mate) if x]
        if len({Path(x).resolve() for x in paths}) != len(paths):
            raise ValueError("Choose distinct reads, regions, mate and reference files")
    if args.utility in ("restore-sam", "restore-gff"):
        allowed = (".sam",) if args.utility == "restore-sam" else (".gff3", ".gff")
    if args.utility == "abif-quality":
        if args.instrument_qc and (args.recheck_report or str(args.input).lower().endswith((".qual", ".qual.gz"))):
            raise ValueError("Instrument QC requires original ABIF files or a mixed ZIP")
        if args.single_review:
            source = str(args.input).lower().removesuffix(".gz")
            if args.qual_batch or args.recheck_report or not source.endswith((".ab1", ".abi", ".qual")):
                raise ValueError("--single-review requires one AB1, ABI or QUAL file without --qual-batch or --recheck-report")
            if source.endswith(".qual") and (args.traces or args.compare_revisions):
                raise ValueError("QUAL has no trace channels or revisions")
        if args.qual_batch:
            is_zip = str(args.input).lower().endswith(".zip")
            if args.recheck_report or (not is_zip and (
                not str(args.input).lower().endswith((".qual", ".qual.gz"))
                or args.traces or args.compare_revisions
            )):
                raise ValueError("--qual-batch requires a QUAL, QUAL.GZ or mixed ZIP without --recheck-report. Only ZIP supports traces and revisions.")
        if args.merge_quality:
            if not args.recheck_report or not str(args.merge_quality).lower().endswith(".zip"):
                raise ValueError("--merge-quality requires --recheck-report and a second ZIP")
            if Path(args.input).resolve() == Path(args.merge_quality).resolve():
                raise ValueError("Choose two distinct quality reports")
        if args.recheck_report and (
            args.traces or args.compare_revisions or args.allow_partial
            or not str(args.input).lower().endswith(".zip")
        ):
            raise ValueError("--recheck-report requires a report ZIP without --traces, --compare-revisions or --allow-partial")
        if args.quality_grid and args.profile_width <= 0:
            raise ValueError("--quality-grid requires positive --profile-width")
        if not 0 <= args.profile_width <= 1000000:
            raise ValueError("Profile width must be in 0..1000000")
        if not 0 <= args.quality_cutoff <= 255:
            raise ValueError("Quality cutoff must be in 0..255")
        if not (
            0 <= args.review_min_percent <= 100 and 0 <= args.review_min_run <= 1000000
        ):
            raise ValueError(
                "Review minimums require 0–100 percent and 0–1000000 positions"
            )
        if (
            args.hide_names
            or args.profile_width
            or (args.quality_cutoff != 20 and not args.compare_revisions)
            or args.review_min_percent
            or args.review_min_run
            or args.allow_partial
        ) and not args.single_review and not args.qual_batch and not str(args.input).lower().endswith(".zip"):
            raise ValueError("Batch quality options require a ZIP, --single-review or --qual-batch")
    if args.utility == "coding-summary":
        if not args.predict and (args.reverse or args.orf_start):
            raise ValueError("CPC2 options require --predict")
        allowed = (".zip",) if args.predict else (".tsv",)
    if args.utility == "gfa-view":
        if bool(args.reference) != bool(args.alignments):
            raise ValueError("Supply --reference and --alignments together")
        if not args.reference and (
            args.min_block,
            args.min_identity,
            args.min_mapq,
        ) != (1, 0.0, 0):
            raise ValueError("Comparison filters require --reference and --alignments")
        if not (
            1 <= args.min_block <= 4294967295
            and 0 <= args.min_identity <= 1
            and 0 <= args.min_mapq <= 254
        ):
            raise ValueError("Invalid graph comparison thresholds")
    if args.utility == "plugin-status":
        allowed = (".html", ".tsv")
        config["audit-tsv"] = suffix == ".tsv"
    if args.utility == "ena-transfer":
        if args.file_group == "public" and (args.resolve_runs or args.run_catalog or args.expand_accessions):
            raise ValueError("Public file lists cannot use run lookup or accession expansion")
        if args.expand_accessions and bool(args.run_catalog) == args.resolve_runs:
            raise ValueError(
                "Expansion requires exactly one of --run-catalog or --resolve-runs"
            )
        if args.import_downloads and (args.reuse or not str(args.import_downloads).lower().endswith(".zip")):
            raise ValueError("--import-downloads requires a ZIP without --reuse")
        if args.audit_downloads and (
            not args.import_downloads or args.fetch or args.resolve_runs
            or args.reuse_retry or args.timeout_seconds
        ):
            raise ValueError("--audit-downloads requires --import-downloads and offline mode without retry merge or timeout")
        previous = args.reuse or args.import_downloads
        if args.reuse_retry and (
            not previous
            or Path(args.reuse_retry).resolve() == Path(previous).resolve()
        ):
            raise ValueError("--reuse-retry requires a separate --reuse or --import-downloads ZIP")
        if args.transfer_stats and not args.fetch:
            raise ValueError("--transfer-stats requires --fetch")
        if args.fasp_resume and (not args.fasp_recv or args.https_fallback):
            raise ValueError("--fasp-resume requires --fasp-recv without HTTPS fallback")
        if args.fasp_recv and (not args.fetch or args.protocol != "aspera"):
            raise ValueError("--fasp-recv requires --fetch with Aspera")
        if args.retry_fasp_74 and (not args.fetch or args.protocol != "aspera"):
            raise ValueError("--retry-fasp-74 requires --fetch with Aspera")
        if args.session_fallback and not args.https_fallback:
            raise ValueError("--session-fallback requires --https-fallback")
        if args.https_fallback and (
            not args.fetch or args.protocol != "aspera" or args.rate_mbps
        ):
            raise ValueError(
                "--https-fallback requires --fetch with Aspera and no rate target"
            )
        if args.keep_completed and not args.fetch:
            raise ValueError("--keep-completed requires --fetch")
        if not 0 <= args.rate_mbps <= 100000 or (
            args.rate_mbps and (not args.fetch or args.protocol != "aspera")
        ):
            raise ValueError(
                "--rate-mbps requires an Aspera fetch and a value from 0 to 100000"
            )
    if args.utility == "fimo-summary":
        if args.collection and (args.other or args.report):
            raise ValueError("--collection cannot be combined with --other or --report")
        if args.other and not args.report:
            raise ValueError("--other requires --report")
        allowed = (".zip",) if args.report or args.collection else (".tsv",)
    if args.utility == "paf-differences":
        if args.allow_unverified_tags and not (args.graph_report and args.report):
            raise ValueError("--allow-unverified-tags requires --graph-report and --report")
        allowed = (".zip",) if args.report else (".tsv",)
    if args.utility == "family-members":
        if args.report_genes and (not args.gene_map or not str(args.input).lower().endswith(".zip")):
            raise ValueError("--report-genes requires a batch ZIP and --gene-map")
        if args.family and args.family_list:
            raise ValueError("Select either --family or --family-list")
        if args.require_all and not args.family_list:
            raise ValueError("--require-all needs --family-list")
    if args.utility == "family-members" and args.family:
        acc = args.family
        if not (
            acc.startswith("IPR")
            and len(acc) == 9
            and acc[3:].isascii()
            and acc[3:].isdigit()
        ):
            raise ValueError("Expected IPR followed by six digits")
    if args.utility == "interpro-table":
        if args.resume_report and (
            not str(args.resume_report).lower().endswith(".zip")
            or args.database == "local" or args.compare_report or args.report_batch
            or args.entry_list or args.evidence != "all"
        ):
            raise ValueError("--resume-report needs a matching SMART or InterPro lookup ZIP without local filters")
        if args.retry_report and (
            not args.resume_report or not str(args.retry_report).lower().endswith(".zip")
            or Path(args.retry_report).resolve() == Path(args.resume_report).resolve()
        ):
            raise ValueError("--retry-report requires a separate ZIP alongside --resume-report")
        if args.keep_completed and not (args.fetch or args.resume_report):
            raise ValueError("--keep-completed requires --fetch or --resume-report")
        if args.entry_matrix and not args.report_batch:
            raise ValueError("--entry-matrix requires --report-batch")
        if args.report_batch and (
            not args.architecture
            or args.fetch
            or args.compare_report
            or not str(args.input).lower().endswith(".zip")
        ):
            raise ValueError(
                "--report-batch requires local ZIP with --architecture and no comparison"
            )
        if args.evidence != "all" and (args.fetch or not args.architecture):
            raise ValueError("--evidence requires local --architecture")
        if args.entry_list and (args.fetch or not args.architecture):
            raise ValueError("--entry-list requires local --architecture")
        if bool(args.fetch or args.resume_report) != (args.database != "local"):
            raise ValueError(
                "Select smart or interpro together with --fetch, or use local without --fetch"
            )
        if args.compare_report and (
            not args.architecture
            or args.fetch
            or not str(args.input).lower().endswith(".zip")
            or not str(args.compare_report).lower().endswith(".zip")
        ):
            raise ValueError(
                "--compare-report requires --architecture and two local ZIP reports"
            )
        allowed = (".zip",) if args.fetch or args.resume_report or args.architecture else (".tsv",)
    if args.utility == "annotation-lookup":
        if args.threads != 1 and not args.diamond:
            raise ValueError("--threads requires --diamond")
        if args.diamond or args.hits:
            if not args.reference or args.fetch or (args.diamond and args.hits):
                raise ValueError(
                    "Use --reference with either --diamond or --hits, without --fetch"
                )
            allowed = (".zip",)
        else:
            if args.reference or args.fetch == bool(args.mapping):
                raise ValueError(
                    "Choose either --mapping or --fetch for ID lookup, without --reference"
                )
            allowed = (".tsv",)
    if args.utility in ("sam-flags", "vcf-summary"):
        sam = args.utility == "sam-flags"
        if not sam:
            if args.report and args.mode not in ("normalize", "call"):
                raise ValueError("--report requires normalize or call mode")
            if (args.mode in ("normalize", "call")) != bool(args.reference):
                raise ValueError(
                    "Provide --reference only for call or normalize mode, where it is required"
                )
            if args.mode != "filter" and (
                args.filter_status != "pass" or args.min_qual != -1
            ):
                raise ValueError("FILTER and QUAL options require filter mode")
            if args.min_qual != -1 and not 0 <= args.min_qual <= 1e300:
                raise ValueError("Expected non-negative QUAL or -1")
            if (
                args.mode == "filter"
                and args.filter_status == "any"
                and args.min_qual == -1
            ):
                raise ValueError("Select a FILTER status or set minimum QUAL")
        if args.region:
            match = re.fullmatch(
                r"[a-zA-Z0-9_.][a-zA-Z0-9_.-]*:([1-9][0-9]{0,18})-([1-9][0-9]{0,18})",
                args.region,
            )
            if (
                args.mode not in ("indexed", "markdup")
                or not match
                or not int(match[1]) <= int(match[2]) < 2**63
            ):
                raise ValueError("Expected an indexed region such as chr1:1-100")
        formats = (
            (".sam", ".bam")
            if sam or args.mode == "call"
            else (".vcf", ".vcf.gz", ".bcf")
        )
        ext = {
            "summary": "tsv",
            "flagstat": "tsv",
            "stats": "txt",
            "sort": "bam" if sam else "bcf",
            "indexed": "zip",
            "markdup": "zip",
            "filter": "vcf",
            "normalize": "zip" if not sam and args.report else "vcf",
            "call": "zip" if not sam and args.report else "vcf",
        }.get(args.mode, args.mode)
        if args.mode != "summary" and not str(args.input).lower().endswith(formats):
            raise ValueError("Expected " + " or ".join(formats))
        if not str(args.output).lower().endswith("." + ext):
            raise ValueError("Expected output ending in ." + ext)
        allowed = None
    if args.utility == "domain-extract":
        if (
            not args.domain.strip()
            or args.domain.strip() != args.domain
            or args.domain == "-"
        ):
            raise ValueError("Expected a domain accession")
        allowed = (".zip",) if args.report else (".fa", ".faa", ".fasta")
    if args.utility == "tabular-hits":
        allowed = (".zip",) if args.diamond else (".tsv",)
    if args.utility == "collinearity-table":
        allowed = (".zip",) if args.positions else (".tsv",)
    if args.utility == "ani-matrix":
        if (args.mode == "pair") != bool(args.other):
            raise ValueError("Provide --other only for pair mode")
        if args.other and Path(args.input).resolve() == Path(args.other).resolve():
            raise ValueError("Expected two different FASTA files")
        if args.mode == "summary" and args.threads != 1:
            raise ValueError("Threads require pair or batch mode")
        allowed = (".tsv",) if args.mode == "summary" else (".zip",)
    if args.utility == "peak-summary":
        if args.mode == "summary":
            if (
                args.control
                or args.genome_size
                or args.broad
                or args.qvalue != 0.05
                or args.broad_cutoff != 0.1
                or args.extension
            ):
                raise ValueError("Choose bed6 or fragments to call peaks")
        elif not 1 <= args.genome_size <= 10**13:
            raise ValueError("Provide a positive effective genome size")
        if not 0 < args.qvalue < 1 or not 0 < args.broad_cutoff < 1:
            raise ValueError("Cutoffs must be between zero and one")
        if args.broad and args.qvalue >= args.broad_cutoff:
            raise ValueError("Broad cutoff must exceed qvalue")
        if not args.broad and args.broad_cutoff != 0.1:
            raise ValueError("Broad cutoff requires --broad")
        if not 0 <= args.extension <= 10**6 or (args.extension and args.mode != "bed6"):
            raise ValueError("Extension only applies to BED6")
        if args.control and Path(args.input).resolve() == Path(args.control).resolve():
            raise ValueError("Control must differ from input")
        allowed = (".tsv",) if args.mode == "summary" else (".zip",)
    if args.utility == "trim-polya":
        if not 1 <= args.min_tail <= 10**9 or not 1 <= args.min_keep <= 10**9:
            raise ValueError("Lengths must be between 1 and 1000000000")
        ext = str(args.input).lower().removesuffix(".gz")
        if ext.endswith((".fq", ".fastq")):
            config["fastq"] = True
            endings = (".fq", ".fastq")
        elif ext.endswith((".fa", ".fasta", ".fna")):
            config["fastq"] = False
            endings = (".fa", ".fasta", ".fna")
        else:
            raise ValueError("Expected FASTA or FASTQ input with optional .gz")
        config["bundle"] = suffix == ".zip"
        config["compressed"] = suffix == ".gz"
        if not config["bundle"] and not str(args.output).lower().removesuffix(
            ".gz"
        ).endswith(endings):
            raise ValueError("Output must match the input format or be ZIP")
        allowed = None
    if args.utility == "delta-view":
        if not 0 <= args.window_bp <= 2**53 - 1:
            raise ValueError("Radius must be 0 to 9007199254740991 bp")
        if args.mode != "estimate" and (
            args.outlier_filter != "deltaSNP" or args.filter_threshold != 0.1
        ):
            raise ValueError("Background options require --mode estimate")
        if not 0 < args.filter_threshold < 0.5 or (
            args.outlier_filter == "Hampel" and args.filter_threshold != 0.1
        ):
            raise ValueError(
                "--filter-threshold requires deltaSNP and a value in (0, 0.5)"
            )
        if args.mode == "simulate":
            sizes = args.bulk_sizes.split(",")
            if len(sizes) > 2 or any(
                not re.fullmatch("[0-9]{1,7}", n) or not 1 <= int(n) <= 1000000
                for n in sizes
            ):
                raise ValueError(
                    "Provide --bulk-sizes HIGH,LOW or one common size (1..1000000)"
                )
            if (
                not 100 <= args.replications <= 1000000
                or not 0 <= args.min_index <= 1
                or not 0 <= args.seed <= 4294967295
            ):
                raise ValueError(
                    "Use 100..1000000 replicates, minimum fraction 0..1 and unsigned 32-bit seed"
                )
        elif (
            args.bulk_sizes
            or args.population != "F2"
            or args.replications != 10000
            or args.min_index != 0.3
            or args.seed != 1
        ):
            raise ValueError("Simulation options require --mode simulate")
        if args.window_bp and args.mode not in (
            "smooth",
            "estimate",
            "qtlseq",
            "simulate",
        ):
            raise ValueError(
                "--window-bp requires smooth, estimate, simulate or qtlseq"
            )
        if (args.counts or args.interpolate) and not (
            args.mode in ("smooth", "estimate", "simulate")
            or (args.mode == "qtlseq" and args.window_bp)
        ):
            raise ValueError(
                "--counts and --interpolate require smooth, estimate, simulate or qtlseq with --window-bp"
            )
        if not 1 <= args.interval <= 100 or not 0 < args.alpha <= 1:
            raise ValueError("Expected interval 1..100 and alpha in (0,1]")
        if (args.mode not in ("qtlseq", "simulate") and args.interval != 99) or (
            args.mode not in ("gprime", "estimate") and args.alpha != 0.05
        ):
            raise ValueError(
                "--interval requires qtlseq or simulate and --alpha requires gprime or estimate"
            )
        allowed = (".svg",) if args.mode == "delta" else (".zip",)
    if args.utility == "alignment-summary":
        if args.strategy == "summary" and (args.kind != "auto" or args.threads != 0):
            raise ValueError("Select a MAFFT strategy for kind or threads")
        allowed = (
            (".tsv",)
            if args.strategy == "summary"
            else (".fa", ".fasta", ".faa", ".fna", ".zip")
        )
        config["bundle"] = suffix == ".zip"
    if args.utility == "tree-support":
        if args.model == "summary" and (args.gamma or args.resamples != 1000):
            raise ValueError("Select an inference model for FastTree options")
        if not 0 <= args.resamples <= 100000:
            raise ValueError("Expected 0..100000 resamples")
        allowed = (".tsv",) if args.model == "summary" else (".nwk", ".newick", ".zip")
        config["bundle"] = suffix == ".zip"
    if args.utility == "lens-compare" and args.fusion_mode != "off":
        keys = {"input", "output", "fusion-mode", "ancestor-top"}
        if args.fusion_mode == "shared":
            keys.update(("other", "blocks", "ancestor-left", "fusion-length"))
            if not all((args.other, args.blocks, args.ancestor_left, args.ancestor_top)) or args.fusion_length < 1:
                raise ValueError("shared requires two lens tables, --blocks, both ancestor tracks and positive --fusion-length")
        else:
            keys.update(("fusion-density", "fusion-side"))
            if not args.ancestor_top or args.fusion_side < 1 or not 0 <= args.fusion_density <= 1:
                raise ValueError("counts requires --ancestor-top, positive --fusion-side and density in [0,1]")
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in keys and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with --fusion-mode {args.fusion_mode}")
        allowed = (".zip",)
    elif args.utility == "lens-compare" and (args.fusion_length, args.fusion_side, args.fusion_density) != (20, 5, 0.3):
        raise ValueError("Fusion options require --fusion-mode")
    elif args.utility == "lens-compare" and args.classify_blocks:
        if not args.ancestor_left or not args.ancestor_top:
            raise ValueError("--classify-blocks requires --ancestor-left and --ancestor-top")
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in {"input", "output", "classify-blocks", "ancestor-left", "ancestor-top",
                           "class-columns", "same-protochromosome", "same-subgenome"} and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with --classify-blocks")
        allowed = (".zip",)
    elif args.utility == "lens-compare" and (args.same_protochromosome or args.same_subgenome
                                              or args.class_columns != "class1,class2"):
        raise ValueError("Classification options require --classify-blocks")
    elif args.utility == "lens-compare" and args.circos:
        if not (args.alignment or args.circle_links) or bool(args.gff_a) == str(args.input).lower().endswith(".zip"):
            raise ValueError("--circos requires --alignment or --circle-links and either wgdi-export ZIP or lens with --gff-a")
        if args.circle_links and not args.circle_regions:
            raise ValueError("--circle-links requires --circle-regions")
        if not (0 < args.circle_radius < float("inf") and 0 < args.ring_width < float("inf")
                and 0.001 <= args.ring_width / args.circle_radius <= 1):
            raise ValueError("Use positive radii with ring width between 0.001 and 1 times the inner radius")
        if not args.alignment and (args.circle_radius, args.ring_width) != (0.2, 0.015):
            raise ValueError("Radius and ring width options require an --alignment track")
        if not 0 < args.circle_gap <= 1:
            raise ValueError("--circle-gap must be positive and at most 1 radian")
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in {"input", "output", "circos", "alignment", "gff-a", "position", "circle-gap", "circle-regions", "circle-links", "circle-radius", "ring-width"} and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with --circos")
        allowed = (".zip",)
    elif args.utility == "lens-compare" and (args.circle_gap != 0.05 or args.circle_regions or args.circle_links
                                               or args.circle_radius != 0.2 or args.ring_width != 0.015):
        raise ValueError("Circle options require --circos")
    elif args.utility == "lens-compare" and args.karyotype:
        if not 0 < args.karyotype_width <= 1:
            raise ValueError("--karyotype-width must be greater than 0 and at most 1")
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in {"input", "output", "karyotype", "karyotype-width"} and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with --karyotype")
        allowed = (".zip",)
    elif args.utility == "lens-compare" and args.karyotype_width != 0.5:
        raise ValueError("--karyotype-width requires --karyotype")
    elif args.utility == "lens-compare" and args.peak_fit == "figure":
        if not 0 <= args.peak_start < args.peak_end <= 1e6 or args.peak_end - args.peak_start > 50:
            raise ValueError("Choose an increasing overlay interval of at most 50 Ks units")
        if len(args.figure_title) > 64 or not (args.figure_title or " ").isprintable():
            raise ValueError("Use a printable title of at most 64 characters")
        allowed = (".zip",)
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in {"input", "other", "output", "peak-fit", "figure-title", "no-shadow", "peak-start", "peak-end"} and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with --peak-fit figure")
    elif args.utility == "lens-compare" and args.peak_fit != "off":
        if not (4 <= args.fit_bins <= 2000 and 0 <= args.peak_start < args.peak_end <= 1e6):
            raise ValueError("Use 4–2000 bins and an increasing Ks interval in 0..1000000")
        if not 1 <= args.fit_components <= 6 or (args.fit_components > 1 and (
            args.peak_fit != "gaussian" or args.fit_bins < args.fit_components * 8
        )):
            raise ValueError("Use 1–6 Gaussian components and at least 8 bins per component for mixtures")
        standalone = {"input", "output", "fit-config", "review-details", "peak-fit", "fit-components", "fit-series", "fit-bins", "peak-start", "peak-end"}
        for option in TOOLS[args.utility]["fields"]:
            key = option["key"]
            if key not in standalone and config[key] != option["default"]:
                raise ValueError(f"--{key} cannot be used with standalone --peak-fit")
        allowed = (".zip",)
    elif args.utility == "lens-compare":
        if args.figure_title or args.no_shadow:
            raise ValueError("Overlay options require --peak-fit figure")
        if args.fit_bins != 200 or args.fit_series != "median" or args.fit_components != 1:
            raise ValueError("Histogram options require --peak-fit histogram or gaussian")
        if args.make_alignment:
            if not args.other or not (args.blocks or args.block_info) or args.alignment:
                raise ValueError(
                    "--make-alignment requires two references and --blocks or --block-info"
                )
            if (
                not args.alignment_class.strip()
                or not -1 <= args.alignment_low <= args.alignment_high < float("inf")
            ):
                raise ValueError("Invalid alignment class or Ks bounds")
            if args.reverse_blocks and (
                not args.blocks or args.ks_peaks or args.correspondence
            ):
                raise ValueError(
                    "--reverse-blocks requires imported blocks without correspondence or density"
                )
            if (
                args.blocks
                and not (args.ks_peaks or args.correspondence)
                and (args.min_pairs, args.max_p, args.max_ks) != (1, 0.01, 3.0)
            ):
                raise ValueError("Use alignment Ks bounds in matrix mode")
        elif (
            args.alignment_class,
            args.alignment_low,
            args.alignment_high,
            args.reverse_blocks,
        ) != ("class1", -1.0, 3.0, False):
            raise ValueError("Matrix generation options require --make-alignment")
        if args.alignment or args.make_alignment:
            if args.alignment and (
                args.other or args.hits or args.blocks or args.gff_b
            ):
                raise ValueError(
                    "Alignment mode uses one reference, without --other, --hits, --blocks or --gff-b"
                )
            if not (
                1 <= args.retain_step <= 1000000
                and 1 <= args.index_gap <= 1000000
                and 0 <= args.index_retention <= 1
                and 0 <= args.index_diff <= 0.5
            ):
                raise ValueError("Invalid retention or P-index options")
        elif not args.other:
            raise ValueError("Supply --other or --alignment")
        elif (
            args.retain_step,
            args.index_gap,
            args.index_retention,
            args.index_diff,
            args.include_neutral,
        ) != (50, 50, 0.05, 0.05, False):
            raise ValueError("Retention and P-index options require --alignment")
        if args.ks_peaks:
            if not (args.blocks or args.pair_ks):
                raise ValueError("--ks-peaks requires --blocks or --pair-ks")
            if not (
                0 <= args.peak_length <= 250000
                and 0 <= args.peak_start < args.peak_end <= 1000000
            ):
                raise ValueError("Invalid Ks density range or length")
        elif (args.peak_length, args.peak_start, args.peak_end) != (3, 0.0, 3.0):
            raise ValueError("Density options require --ks-peaks")
        if args.correspondence or args.ks_peaks:
            if not args.correspondence and (
                args.corr_min,
                args.corr_p,
                args.tandem_max,
                args.ks_hit,
            ) != (5, 0.2, 0.5, 0.5):
                raise ValueError(
                    "Correspondence-specific filters require --correspondence"
                )
            if not (args.blocks or args.block_info):
                raise ValueError("--correspondence requires --blocks or --block-info")
            if not (
                1 <= args.corr_min <= 250000
                and 0 <= args.corr_p <= 1
                and 0 <= args.tandem_max <= 1
                and 0 <= args.tandem_distance <= 1000000000
                and 1 <= args.homo_index <= 5
                and -1 <= args.homo_low <= args.homo_high <= 1
                and -1 <= args.ks_low <= args.ks_high < float("inf")
                and 0 <= args.ks_hit <= 1
            ):
                raise ValueError("Invalid correspondence threshold or range")
            if args.tandem_distance != 200 and not args.exclude_tandem:
                raise ValueError("--tandem-distance requires --exclude-tandem")
        elif (
            args.corr_min,
            args.corr_p,
            args.tandem_max,
            args.exclude_tandem,
            args.tandem_distance,
            args.homo_index,
            args.homo_low,
            args.homo_high,
            args.ks_low,
            args.ks_high,
            args.ks_hit,
        ) != (5, 0.2, 0.5, False, 200, 1, -1.0, 1.0, -1.0, 3.0, 0.5):
            raise ValueError("Correspondence filters require --correspondence")
        if args.block_info:
            if not args.chain_blocks or not 1 <= args.info_repeat <= 100000:
                raise ValueError(
                    "--block-info requires --chain-blocks and --info-repeat in 1..100000"
                )
        elif args.info_repeat != 20 or args.pair_ks:
            raise ValueError("--pair-ks and --info-repeat require --block-info")
        if args.ks_column != "ks_NG86" and not args.pair_ks:
            raise ValueError("--ks-column requires --pair-ks")
        if args.comparison == "chromosomes" and (
            not args.chain_blocks or args.multiple >= args.repeat_number
        ):
            raise ValueError(
                "Chromosome grading requires --chain-blocks and --multiple < --repeat-number"
            )
        if args.chain_blocks:
            if not args.hits or args.position != "order":
                raise ValueError("--chain-blocks requires --hits and --position order")
            if not (
                2 <= args.chain_gap <= 10000
                and 3 <= args.chain_min <= 250000
                and 0 <= args.chain_p <= 1
            ):
                raise ValueError("Invalid chain gap, minimum anchors or P-value")
        elif args.stable_chains or (args.chain_gap, args.chain_min, args.chain_p) != (
            25,
            5,
            1.0,
        ):
            raise ValueError("Chain options require --chain-blocks")
        if (
            not args.blocks
            and not args.pair_ks
            and (args.min_pairs, args.max_p, args.max_ks)
            != (
                1,
                0.01,
                3.0,
            )
        ):
            raise ValueError("Plot filters require --blocks or --pair-ks")
        if args.hits and args.blocks:
            raise ValueError("Select either --hits or --blocks")
        if args.hits:
            if not (
                1 <= args.multiple <= args.repeat_number <= 100000
                and 0 < args.evalue < float("inf")
                and 0 <= args.score <= 1000000000
            ):
                raise ValueError("Invalid WGDI score, E-value or rank limits")
        elif (
            args.ancestor_left
            or args.ancestor_top
            or (args.gff_a and not (args.alignment or args.make_alignment))
            or (args.gff_b and not args.make_alignment)
            or args.blast_reverse
            or (
                args.position,
                args.score,
                args.evalue,
                args.multiple,
                args.repeat_number,
            )
            != ("order", 100, 1e-5, 1, 10)
        ):
            raise ValueError("Ranked plot options require --hits")
        for path, gff in ((args.input, args.gff_a), (args.other, args.gff_b)):
            if bool(gff) != bool(
                (
                    args.hits
                    or args.make_alignment
                    or (args.alignment and path == args.input)
                )
                and not str(path).lower().endswith(".zip")
            ):
                raise ValueError(
                    "Supply each reference lens with its WGDI GFF, or use a WGDI ZIP alone"
                )
        allowed = (".zip",) if args.blocks or args.hits or args.alignment else (".tsv",)
    if args.utility == "coords-summary":
        if args.other and Path(args.other).resolve() == Path(args.input).resolve():
            raise ValueError("Choose two different FASTA files")
        if not args.other and args.threads != 1:
            raise ValueError("Threads require a second assembly")
        allowed = (".zip",) if args.other else (".tsv",)
    if args.utility == "set-similarity":
        if args.copy_counts and (args.assemblies or args.comparisons):
            raise ValueError("Count matrix mode cannot use coordinate or assembly inputs")
        if (
            args.save_project or args.project_add or (args.project_groups and not args.cluster_sets)
        ) and not args.comparisons:
            raise ValueError("Project options require --comparisons")
        if args.ordered_blocks and not args.shared_reference.strip():
            raise ValueError("--ordered-blocks requires --shared-reference")
        if args.shared_reference and not (args.assemblies or args.comparisons):
            raise ValueError("Shared coverage requires --comparisons or --assemblies")
        if args.assemblies and args.comparisons:
            raise ValueError("Choose assemblies or existing comparisons")
        if not args.assemblies and args.threads != 1:
            raise ValueError("Threads require --assemblies")
        if args.cluster_sets and (args.comparisons or args.assemblies):
            raise ValueError("--cluster-sets requires a membership table")
        if args.cluster_sets or args.comparisons or args.assemblies:
            allowed = (".zip",)
        elif suffix == ".zip":
            raise ValueError(
                "ZIP output requires --comparisons, --assemblies or --cluster-sets"
            )
    if args.utility == "block-ribbons":
        if args.auto_layout and args.layout:
            raise ValueError("Choose automatic or explicit layout, not both")
        if (args.interactive or args.second or args.marks) and not (
            args.layout or args.auto_layout
        ):
            raise ValueError(
                "Choose --layout or --auto-layout for additional tracks, marks or interactive mode"
            )
        allowed = (".html",) if args.interactive else (".svg",)
    if args.utility == "cell-counts":
        if args.seurat:
            if not (
                1 <= args.min_features <= 1000000
                and 2 <= args.pcs <= 50
                and 0 < args.resolution <= 10
            ):
                raise ValueError(
                    "Expected min features 1..1000000, PCs 2..50, resolution (0,10]"
                )
            allowed = (".zip",)
        elif (args.min_features, args.pcs, args.resolution) != (
            1,
            10,
            0.8,
        ) or suffix == ".zip":
            raise ValueError("Seurat parameters and ZIP require --seurat")
    if args.utility == "weighted-adjacency":
        if (args.dynamic or args.auto_power) and not args.modules:
            raise ValueError("Power selection and dynamic cut require --modules")
        if args.dynamic and args.cut_height != 0.25:
            raise ValueError("Manual cut height conflicts with dynamic cut")
        if not 0 <= args.deep_split <= 4 or (not args.dynamic and args.deep_split != 2):
            raise ValueError("Choose deep split 0..4 with dynamic cut")
        if not 0 <= args.fit_cutoff <= 1 or (
            not args.auto_power and args.fit_cutoff != 0.85
        ):
            raise ValueError("Choose fit cutoff 0..1 with automatic power")
        if args.modules:
            if not 0 <= args.cut_height <= 1 or not 2 <= args.min_size <= 500:
                raise ValueError("Expected cut height 0..1 and minimum size 2..500")
            allowed = (".zip",)
        elif args.cut_height != 0.25 or args.min_size != 2 or suffix == ".zip":
            raise ValueError("Module settings and ZIP require --modules")
    if args.utility == "set-enrichment":
        if args.report:
            allowed = (".zip",)
        elif suffix == ".zip":
            raise ValueError("ZIP requires --report")
    if args.utility == "form-builder":
        if args.store_forms:
            if args.program or args.link_files or args.desktop:
                raise ValueError("--store-forms requires a row list, without program, linked files or desktop")
            allowed = (".json",) if args.oggi_form else (".zip",)
        elif not args.program.strip():
            raise ValueError("Provide --program or choose --store-forms")
    if args.utility == "form-builder" and args.link_files and (
        not args.oggi_form or "," not in args.program
    ):
        raise ValueError("--link-files requires --oggi-form and multiple commands")
    if args.utility == "form-builder" and args.oggi_form and not args.store_forms:
        if args.desktop:
            raise ValueError("Choose either --oggi-form or --desktop")
        allowed = (".json",)
        programs = [part.strip() for part in args.program.split(",")]
        if len(programs) > 32 or not all(programs):
            raise ValueError("Choose 1–32 registered OGGI commands or store rows")
        if len(programs) == 1:
            config.update(native_form_config(programs[0]))
        else:
            config["form-steps"] = [native_form_config(name) for name in programs]
    if args.utility == "form-builder" and args.desktop:
        allowed = (".zip",)
    if args.utility == "ranked-sets": allowed = (".tsv", ".txt")
    if args.utility == "tree-diagram": allowed = (".svg",)
    if args.utility == "genome-summary":
        if args.report:
            if not (
                1 <= args.minimum_length <= 10**15
                and 1 <= args.gap_size <= 10**15
                and 0 <= args.reference_size <= 10**15
            ):
                raise ValueError(
                    "Invalid report lengths (minimum and gap must be positive, reference nonnegative, maximum 10^15)"
                )
        elif (args.minimum_length, args.gap_size, args.reference_size) != (1, 10, 0):
            raise ValueError("Length settings require --report")
        if args.distribution or args.report:
            allowed = (".zip",)
        elif suffix == ".zip":
            raise ValueError("ZIP requires --distribution or --report")
    if (
        args.utility == "qpcr-summary"
        and not config["interactive"]
        and suffix in (".html", ".htm")
    ):
        raise ValueError("HTML requires --interactive")
    if args.utility == "pan-core-table" and config["repeats"]:
        allowed = (".zip",)
    if args.utility == "pan-core-table" and not config["repeats"] and suffix == ".zip":
        raise ValueError("ZIP requires positive --repeats")
    if (
        args.utility == "sequence-clean"
        and config["only-atgc"]
        and config["convert"] == "dna-to-rna"
    ):
        raise ValueError("ATGC-only cannot be combined with RNA output")
    if allowed and suffix not in allowed:
        raise ValueError("Choose output ending in " + " or ".join(allowed))
    return config


def sources(args):
    config = options(args)
    return [
        config[f["key"]]
        for f in TOOLS[args.utility]["fields"]
        if f["kind"] == "file" and config[f["key"]]
    ]


def resolve_program(name):
    found = shutil.which(name)
    if found and Path(found).is_absolute():
        return found
    candidates = [
        Path("/opt/homebrew/bin") / name,
        Path("/usr/local/bin") / name,
        Path("/usr/bin") / name,
    ]
    if name == "Rscript":
        candidates.extend(
            [
                Path.home() / ".local/share/oggi/r-runtime/bin/Rscript",
                Path("/Library/Frameworks/R.framework/Resources/bin/Rscript"),
            ]
        )
    if name == "ascp":
        candidates.extend(
            [
                Path.home() / ".local/share/oggi/aspera/bin/ascp",
                Path.home() / ".aspera/connect/bin/ascp",
                Path("/Applications/IBM Aspera Connect.app/Contents/Resources/ascp"),
            ]
        )
    if name == "CPC2.py":
        candidates.append(Path.home() / ".local/share/oggi/cpc2-runtime/bin/CPC2.py")
    if name == "diamond":
        candidates.append(Path.home() / ".local/share/oggi/diamond-runtime/bin/diamond")
    if name == "MCScanX":
        candidates.append(Path.home() / ".local/share/oggi/mcscanx-runtime/bin/MCScanX")
    if name == "miniprot":
        candidates.append(
            Path.home() / ".local/share/oggi/miniprot-runtime/bin/miniprot"
        )
    if name == "blat":
        candidates.append(Path.home() / ".local/share/oggi/blat-runtime/bin/blat")
    if name == "bwa-mem2":
        candidates.append(Path.home() / ".local/share/oggi/bwa-runtime/bin/bwa-mem2")
    if name in ("nucmer", "show-coords"):
        candidates.append(Path.home() / ".local/share/oggi/mummer-runtime/bin" / name)
    if name == "fastANI":
        candidates.append(Path.home() / ".local/share/oggi/fastani-runtime/bin/fastANI")
    if name == "macs2":
        candidates.append(Path.home() / ".local/share/oggi/macs2-runtime/bin/macs2")
    if name == "mafft":
        candidates.append(Path.home() / ".local/share/oggi/mafft-runtime/bin/mafft")
    if name == "FastTree":
        candidates.extend(
            [
                Path.home() / ".local/share/oggi/fasttree-runtime/bin/FastTree",
                Path("/opt/homebrew/bin/fasttree"),
                Path("/usr/local/bin/fasttree"),
            ]
        )
        if (lower := shutil.which("fasttree")) and Path(lower).is_absolute():
            candidates.append(Path(lower))
    if name in ("hisat2-align-s", "hisat2-build-s"):
        candidates.append(Path.home() / ".local/share/oggi/hisat2-runtime/bin" / name)
    if name == "freebayes":
        candidates.append(
            Path.home() / ".local/share/oggi/freebayes-runtime/bin/freebayes"
        )
    if name in ("samtools", "bcftools"):
        candidates.append(Path.home() / ".local/share/oggi/hts-runtime/bin" / name)
    if name == "soffice":
        candidates.append(Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"))
    if name in ("soffice", "pdftoppm"):
        candidates.append(
            Path.home()
            / ".cache/codex-runtimes/codex-primary-runtime/dependencies/bin/override"
            / name
        )
    return next(
        (str(p) for p in candidates if p.is_file() and os.access(p, os.X_OK)), None
    )


def seurat_runtime():
    local = Path.home() / ".local/share/oggi/seurat-runtime/bin/Rscript"
    if local.is_file() and os.access(local, os.X_OK):
        return str(local)
    return resolve_program("Rscript")


# Audited execution routes for the migration catalog. An unknown command
# must remain unclassified until its backend selection has been reviewed.
LOCAL_ROUTES = (
    "ranked-sets", "tree-diagram", "abif-quality",
    "annotation-diff",
    "barplot",
    "batch-bubble",
    "batch-sub",
    "bed-extract",
    "bed-intersect",
    "block-ribbons",
    "bubble-filter",
    "correlation-matrix",
    "corrplot",
    "cytoscape-export",
    "delta-view",
    "domain-extract",
    "draw-overlay",
    "excel-to-tab",
    "family-members",
    "fasta-revcomp",
    "fasta-sort-length",
    "fasta-summary",
    "fastq-to-fasta",
    "fimo-summary",
    "form-builder",
    "gene-windows",
    "genome-summary",
    "gfa-view",
    "go-bubble",
    "interval-annotate",
    "interval-genes",
    "interval-view",
    "intron-gxf",
    "lens-compare",
    "local-dictionary",
    "manhattan-plot",
    "matrix-pca",
    "motif-crosswalk",
    "newick-tips",
    "paf-differences",
    "pan-core-table",
    "pdf-words",
    "plant-landmarks",
    "protein-summary",
    "pubmed-summary",
    "qpcr-summary",
    "qr-code",
    "ranbow-eval",
    "random-player",
    "random-select",
    "relative-expression",
    "repeat-mask",
    "rolling-draw",
    "sample-distance",
    "sankey-plot",
    "sequence-clean",
    "sequence-sort",
    "set-enrichment",
    "set-overlap",
    "split-records",
    "super-corrplot",
    "table-join",
    "tile-survey",
    "tree-root",
    "trim-polya",
    "valley-post",
    "volcano-plot",
    "web-directory",
    "wgdi-export",
)
BACKEND_ROUTES = {
    "r-packages": (
        "运行环境检查",
        "Rscript Seurat-R",
        "本机版本查询、加载诊断和快照导出，复核快照无需 R，扫描托管目录也无需 R",
    ),
    "cell-counts": ("可选后端", "Seurat-R", "--seurat"),
    "weighted-adjacency": ("可选后端", "Rscript", "--dynamic"),
    "count-contrast": ("可选后端", "Rscript", "--deseq2 或启用 --batch"),
    "peak-summary": ("可选后端", "macs2", "非 summary 模式"),
    "interpro-table": ("可选后端", "curl", "--fetch"),
    "coding-summary": ("可选后端", "CPC2.py", "--predict"),
    "ani-matrix": ("可选后端", "fastANI", "非 summary 模式"),
    "psl-summary": ("可选后端", "blat", "--reference"),
    "tabular-hits": ("可选后端", "diamond", "--diamond"),
    "paf-summary": ("可选后端", "miniprot", "--reference"),
    "alignment-summary": ("可选后端", "mafft", "非 summary 策略"),
    "tree-support": ("可选后端", "FastTree", "非 summary 模型"),
    "collinearity-table": (
        "可选后端",
        "MCScanX diamond",
        "--positions 使用 MCScanX，--diamond 增加 DIAMOND",
    ),
    "genome-dotplot": (
        "可选后端",
        "MCScanX diamond",
        "--mcscanx 或 --diamond，后者增加 DIAMOND",
    ),
    "coords-summary": ("可选后端", "nucmer show-coords", "--other"),
    "set-similarity": ("可选后端", "nucmer show-coords", "--assemblies"),
    "annotation-lookup": (
        "可选后端",
        "curl diamond",
        "--fetch 使用 curl，--diamond 使用 DIAMOND",
    ),
    "bwa-map": ("必需后端", "bwa-mem2", "比对"),
    "sam-flags": ("可选后端", "samtools", "非 summary 模式"),
    "vcf-summary": (
        "可选后端",
        "bcftools samtools",
        "非 summary 模式使用 bcftools，normalize 和 call 另需 samtools",
    ),
    "freebayes-call": ("必需后端", "freebayes samtools bcftools", "计算及文件处理"),
    "restore-sam": ("可选后端", "hisat2-align-s hisat2-build-s", "--reference"),
    "restore-gff": ("可选后端", "miniprot", "--reference"),
    "ena-transfer": (
        "可选后端",
        "ascp curl",
        "--resolve-runs 用 curl，--fetch 按协议择一，Aspera 另需认证，--https-fallback 备用传输需 curl",
    ),
    "video-fetch": (
        "可选后端",
        "yt-dlp ffmpeg ffprobe",
        "--fetch 使用 yt-dlp，合并及检查视工具而定",
    ),
    "slides-export": (
        "可选后端",
        "soffice pdftoppm",
        "--render office 或 image-pdf，native 和 layers 不调用外部程序",
    ),
    "paper-fetch": ("可选后端", "curl", "--fetch"),
}


def backend_inventory():

    routes = dict.fromkeys(
        LOCAL_ROUTES, ("Rust 本地处理", "", "当前命令不调用外部计算程序")
    )
    routes.update(BACKEND_ROUTES)
    probes = {item for _, programs, _ in routes.values() for item in programs.split()}
    installed = []
    for dep in sorted(probes):
        if dep == "Seurat-R":
            found = seurat_runtime()
        else:
            found = resolve_program(dep)
        if found:
            installed.append(dep)
    return {"routes": routes, "installed": installed}


def check_programs(args):
    if getattr(args, "r_profile", "standard") != "standard":
        local = Path.home() / ".local/share/oggi/seurat-runtime/bin/Rscript"
        return {
            "rscript": resolve_program("Rscript")
            if args.r_profile != "seurat"
            else None,
            "seurat-script": str(local)
            if args.r_profile != "default"
            and local.is_file()
            and os.access(local, os.X_OK)
            else None,
        }
    if args.utility == "coding-summary" and args.predict:
        program = resolve_program("CPC2.py")
        if not program:
            raise ValueError("Install the CPC2.py standalone Python 3 runtime")
        return {"cpc2": program}
    if args.utility == "restore-sam" and args.reference:
        programs = {
            name: resolve_program(name) for name in ("hisat2-align-s", "hisat2-build-s")
        }
        if not all(programs.values()):
            raise ValueError(
                "Install HISAT2 including hisat2-align-s and hisat2-build-s"
            )
        return programs
    if args.utility == "freebayes-call" or (
        args.utility == "vcf-summary" and args.mode in ("normalize", "call")
    ):
        required = ["samtools", "bcftools"]
        if args.utility == "freebayes-call":
            required.append("freebayes")
        programs = {name: resolve_program(name) for name in required}
        missing = [name for name, path in programs.items() if not path]
        if missing:
            raise ValueError("Missing local tools: " + ", ".join(missing))
        return programs
    if args.utility in ("paf-summary", "restore-gff") and args.reference:
        program = resolve_program("miniprot")
        if not program:
            raise ValueError("Install local Miniprot (miniprot)")
        return {"miniprot": program}
    if args.utility == "psl-summary":
        if args.reference:
            program = resolve_program("blat")
            if not program:
                raise ValueError("Install local UCSC BLAT (blat)")
            return {"blat": program}
        if args.report:
            raise ValueError("--report requires --reference")
        return {}
    if args.utility == "bwa-map":
        program = resolve_program("bwa-mem2")
        if not program:
            raise ValueError("Install local BWA-MEM2 (bwa-mem2)")
        return {"bwa-mem2": program}
    if (args.utility == "coords-summary" and args.other) or (
        args.utility == "set-similarity" and args.assemblies
    ):
        programs = {k: resolve_program(k) for k in ("nucmer", "show-coords")}
        if not all(programs.values()):
            raise ValueError("Install local MUMmer 4 (nucmer and show-coords)")
        return programs
    programs = {}
    if (
        args.utility
        in ("tabular-hits", "genome-dotplot", "collinearity-table", "annotation-lookup")
        and args.diamond
    ):
        diamond = resolve_program("diamond")
        if not diamond:
            raise ValueError("Install DIAMOND to compare protein files")
        programs["diamond-bin"] = diamond
        if args.utility in ("tabular-hits", "annotation-lookup"):
            return programs
    if (args.utility == "collinearity-table" and args.positions) or (
        args.utility == "genome-dotplot" and (args.mcscanx or args.diamond)
    ):
        program = resolve_program("MCScanX")
        if not program:
            raise ValueError("Install MCScanX to compute blocks")
        return {**programs, "mcscanx-bin": program}
    if args.utility == "ani-matrix" and args.mode != "summary":
        program = resolve_program("fastANI")
        if not program:
            raise ValueError("Install FastANI for comparisons")
        return {"fastani": program}
    if args.utility == "peak-summary" and args.mode != "summary":
        program = resolve_program("macs2")
        if not program:
            raise ValueError("Install MACS2 for peak calling")
        return {"macs2": program}
    if args.utility == "alignment-summary" and args.strategy != "summary":
        program = resolve_program("mafft")
        if not program:
            raise ValueError("Install MAFFT for alignment")
        return {"mafft": program}
    if args.utility == "tree-support" and args.model != "summary":
        program = resolve_program("FastTree")
        if not program:
            raise ValueError("Install FastTree for tree inference")
        return {"fasttree": program}
    if args.utility in ("interpro-table", "annotation-lookup") and args.fetch:
        curl = resolve_program("curl")
        if not curl:
            raise ValueError("EMBL-EBI lookup requires curl")
        return {"curl": curl}
    if args.utility in ("sam-flags", "vcf-summary") and args.mode != "summary":
        program = "samtools" if args.utility == "sam-flags" else "bcftools"
        path = resolve_program(program)
        if not path:
            raise ValueError(f"{args.mode} requires local {program}")
        return {program: path}
    if args.utility == "r-packages" and (args.from_snapshot or args.scan_libraries):
        return {}
    if args.utility == "r-packages" and (args.runtime_report or args.snapshot):
        return {
            "rscript": resolve_program("Rscript"),
            "seurat-script": seurat_runtime(),
        }
    if args.utility == "cell-counts" and args.seurat:
        r = seurat_runtime()
        if not r:
            raise ValueError("Seurat analysis requires Rscript and Seurat 5 or newer")
        return {"rscript": r}
    if args.utility == "ena-transfer":
        programs = {}
        if args.resolve_runs or (
            args.fetch and (args.protocol == "https" or args.https_fallback)
        ):
            curl = resolve_program("curl")
            if not curl and (args.resolve_runs or not (args.reuse or args.import_downloads)):
                raise ValueError("ENA lookup and HTTPS transfers require curl")
            programs["curl"] = curl
        if args.fetch and args.protocol == "aspera":
            program = resolve_program("ascp")
            # Rust resolves the user-local setting only when a transfer is needed.
            if not program and not (
                args.reuse or args.import_downloads or args.https_fallback or args.fasp_resume
            ):
                raise ValueError("ENA transfer requires ascp and a local ENA key or OGGI_ENA_AUTH")
            programs["ascp"] = program
        return programs
    if args.utility == "weighted-adjacency" and args.dynamic:
        r = resolve_program("Rscript")
        if not r:
            raise ValueError("Dynamic cut requires Rscript and dynamicTreeCut")
        return {"rscript": r}
    if args.utility in ("r-packages", "count-contrast"):
        r = resolve_program("Rscript")
        if not r and (
            getattr(args, "deseq2", False) or getattr(args, "batch", "off") != "off"
        ):
            raise ValueError(
                "Model fitting requires Rscript and the selected R packages"
            )
        return {"rscript": r}
    if args.utility == "slides-export" and args.render in ("native", "layers"):
        return {}
    required = {
        "slides-export": ["soffice", "pdftoppm"],
        "paper-fetch": ["curl"],
        "video-fetch": ["yt-dlp"],
    }.get(args.utility, [])
    if args.utility in ("paper-fetch", "video-fetch") and not args.fetch:
        return {}
    resolved = {}
    if args.utility == "video-fetch":
        for name in ("ffmpeg", "ffprobe"):
            if path := resolve_program(name):
                resolved[name] = path
    for program in required:
        found = resolve_program(program)
        if not found:
            raise ValueError(f"Missing local dependency: {program}")
        resolved[program] = found
    return resolved


def snapshot_count(path, label="snapshot"):
    # The Rust ZIP reader indexes entries by filename, collapsing duplicates.
    # Inspect the original central directory before accepting its indexed view.
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = {item.filename for item in entries}
            if len(names) != len(entries):
                raise ValueError(f"Duplicate {label} path")
            if any(item.orig_filename != item.filename for item in entries):
                raise ValueError(f"Ambiguous {label} path")
            return len(entries)
    except (zipfile.BadZipFile, NotImplementedError) as exc:
        raise ValueError(f"Invalid {label} ZIP") from exc


def run(args):
    try:
        binary = backend(args)
        for path in sources(args):
            if not Path(path).is_file():
                raise ValueError(f"Missing input file: {path}")
        config = options(args)
        if args.utility == "interpro-table" and args.resume_report:
            config["resume-entries"] = snapshot_count(args.resume_report, "annotation report")
            if args.retry_report:
                config["retry-entries"] = snapshot_count(args.retry_report, "annotation retry report")
        if (args.utility == "interpro-table" and args.architecture and args.database == "local"
                and not args.report_batch and str(args.input).lower().endswith(".zip")):
            config["entry-count"] = snapshot_count(args.input, "annotation report")
            if args.compare_report:
                config["compare-entries"] = snapshot_count(args.compare_report, "second annotation report")
        if args.utility == "interpro-table" and args.report_batch:
            config["batch-entries"] = snapshot_count(args.input, "annotation batch")
        if args.utility == "lens-compare":
            for k, path in (("a", args.input), ("b", args.other)):
                if str(path).lower().endswith(".zip"):
                    config["entries-" + k] = snapshot_count(path, "WGDI")
        if args.utility == "slides-export":
            config["entry-count"] = snapshot_count(args.input, "PPTX")
        if args.utility == "ena-transfer" and (args.reuse or args.import_downloads):
            config["entry-count"] = snapshot_count(args.reuse or args.import_downloads, "ENA results")
            if args.reuse_retry:
                config["retry-entries"] = snapshot_count(
                    args.reuse_retry, "ENA retry results"
                )
        if args.utility == "bubble-filter" and str(args.input).lower().endswith(".zip"):
            config["entry-count"] = snapshot_count(args.input, "bubble data")
        if args.utility == "paf-differences" and args.graph_report:
            if not args.report:
                raise ValueError("--graph-report requires --report")
            config["entry-count"] = snapshot_count(args.graph_report, "graph report")
        if args.utility == "abif-quality" and str(args.input).lower().endswith(".zip"):
            config["entry-count"] = snapshot_count(args.input, "ABIF")
            if args.merge_quality:
                if Path(args.input).samefile(args.merge_quality):
                    raise ValueError("Choose two distinct quality reports")
                config["merge-entries"] = snapshot_count(args.merge_quality, "second quality report")
        if args.utility == "ranbow-eval":
            if args.group_ids and (
                not args.other or args.by_shard or args.summary_only
            ):
                raise SystemExit(
                    "--group-ids requires --other without --by-shard or --summary-only"
                )
            if (args.by_shard or args.summary_only) and not args.other:
                raise SystemExit("Ranbow comparison requires --other")
            if args.by_shard and args.summary_only:
                raise SystemExit("Cannot combine --by-shard with --summary-only")
            if args.other and str(args.other).lower().endswith(".zip"):
                config["other-entries"] = snapshot_count(
                    args.other, "Ranbow evaluation"
                )
        if args.utility == "ranbow-eval" and str(args.input).lower().endswith(".zip"):
            config["entry-count"] = snapshot_count(args.input, "Ranbow evaluation")
        if args.utility == "family-members" and str(args.input).lower().endswith(
            ".zip"
        ):
            config["entry-count"] = snapshot_count(args.input, "family annotation")
        if args.utility == "domain-extract" and str(args.matches).lower().endswith(
            ".zip"
        ):
            config["entry-count"] = snapshot_count(args.matches, "domain annotation")
        if args.utility == "fimo-summary" and args.collection:
            config["entry-count"] = snapshot_count(args.input, "FIMO")
        if args.utility == "ani-matrix" and args.mode == "batch":
            config["entry-count"] = snapshot_count(args.input, "FastANI batch")
        if (
            args.utility == "set-overlap"
            or (args.utility == "set-similarity" and not (args.assemblies or args.comparisons))
        ) and str(args.input).lower().endswith(".zip"):
            config["membership-entries"] = snapshot_count(args.input, "membership")
        if args.utility == "set-similarity" and (args.assemblies or args.comparisons):
            config["entry-count"] = snapshot_count(args.input, "assembly batch")
            if args.project_add:
                config["project-entries"] = snapshot_count(
                    args.project_add, "comparison project"
                )
        if args.utility == "r-packages" and args.from_snapshot:
            config["snapshot-entries"] = snapshot_count(
                args.from_snapshot, "R snapshot"
            )
        if args.utility == "r-packages" and args.baseline_snapshot:
            config["baseline-entries"] = snapshot_count(
                args.baseline_snapshot, "R baseline snapshot"
            )
        config.update(check_programs(args))
        if args.utility == "plugin-status":
            from oggi.agents.tools.registry import names

            if args.catalog_gaps:
                from .tbtools_map import records

                config["catalog"] = [
                    [r["row"], r["code"], r["name"], r["command"]] for r in records()
                ]
            config["registered"] = names()
            config.update(backend_inventory())
        with (
            _output(args.output) as out,
            tempfile.TemporaryDirectory(prefix="oggi-export-") as scratch,
        ):
            config["scratch"] = scratch
            if args.utility == "form-builder" and args.store_forms:
                from .tbtools_map import records

                # Keep the complete installed schema out of the process argument list.
                rows = records()
                schemas = {r["command"]: FORM_FIELDS[r["command"]] for r in rows if r["command"]}
                Path(scratch, "forms.json").write_text(
                    json.dumps({"rows": rows, "schemas": schemas}), encoding="utf-8"
                )
            proc = subprocess.run(
                [str(binary), args.utility, json.dumps(config)],
                check=False,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.PIPE,
            )
            if proc.returncode:
                raise ValueError(
                    proc.stderr.decode("utf8", "replace").strip()
                    or f"Rust exit {proc.returncode}"
                )
    except (OSError, ValueError) as exc:
        raise SystemExit(f"{args.utility}: {exc}") from None

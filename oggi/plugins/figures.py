"""Publication-sized, editable comparative genomics figures."""
import csv
import math
from pathlib import Path

KINDS = ("copy-number", "presence-absence", "occupancy", "pan-core", "gene-tree", "domains", "synteny")


def output_path(source, kind, requested=None):
    path = Path(requested) if requested else Path(source).with_name(Path(source).stem + "." + kind + ".pdf")
    return path if path.suffix else path.with_suffix(".pdf")


def add_parser(sp):
    parser = sp.add_parser("figure", help="plot gene-family results as editable PDF or SVG")
    parser.add_argument("kind", choices=KINDS)
    parser.add_argument("--input", required=True, help="labeled tab-separated counts, Newick tree, or feature table")
    parser.add_argument("-o", "--output", help="default: INPUT_STEM.KIND.pdf; use .svg for SVG output")
    parser.add_argument("--width-mm", type=float, default=150)
    parser.add_argument("--height-mm", type=float, default=90)
    parser.set_defaults(func=render)
    return parser


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        rows = list(csv.reader(src, delimiter="\t"))
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(r) != len(rows[0]) for r in rows):
        raise ValueError("Expected a rectangular tab-separated table with a header.")
    return rows[0], rows[1:]


def pan_core_expectations(frequencies):
    """Mean union and intersection for uniform subsets of each size, without replacement."""
    import numpy as np
    n = len(frequencies) - 1
    occupied = np.arange(n + 1)
    # Entry r is the probability that all sampled assemblies lie in a set of size r.
    probability = np.ones(n + 1)
    pan, core = [], []
    for drawn in range(n):
        probability *= np.maximum(occupied - drawn, 0) / (n - drawn)
        core.append(float(probability @ frequencies))
        pan.append(float((1 - probability[::-1]) @ frequencies))
    return pan, core


def matrix_plot(ax, path, kind):
    import numpy as np
    aggregate = kind in {"occupancy", "pan-core"}
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, delimiter="\t")
        columns = next(reader, [])[1:]
        if not columns or not all(columns) or len(set(columns)) != len(columns):
            raise ValueError("Assembly identifiers must be nonempty and unique.")
        labels = {}
        rows = []
        frequencies = np.zeros(len(columns) + 1, dtype=np.int64)
        excluded = 0
        for row in reader:
            if len(row) != len(columns) + 1:
                raise ValueError("Expected a rectangular tab-separated table with a header.")
            family = row[0]
            if not family or family in labels:
                raise ValueError("Family identifiers must be nonempty and unique.")
            labels[family] = None
            values = np.array([np.nan if cell in ("", "NA", ".") else float(cell) for cell in row[1:]])
            measured = values[~np.isnan(values)]
            if not np.isfinite(measured).all() or (measured < 0).any() or (measured % 1).any():
                raise ValueError("Use non-negative integer locus counts; NA marks unassessed cells.")
            if aggregate:
                if measured.size == len(columns):
                    frequencies[np.count_nonzero(measured)] += 1
                else:
                    excluded += 1
            else:
                rows.append(values)
    if aggregate:
        included = len(labels) - excluded
        if not included:
            raise ValueError("At least one family must be assessed across all assemblies.")
        print(f"{included} completely assessed families across {len(columns)} assemblies; "
              f"{excluded} families excluded for missing assessments.")
        if kind == "pan-core":
            from matplotlib.ticker import MaxNLocator
            pan, core = pan_core_expectations(frequencies)
            x = range(1, len(columns) + 1)
            marker = "o" if len(columns) == 1 else None
            ax.plot(x, pan, color="#4393C3", marker=marker, label="Pan", linewidth=1.1)
            ax.plot(x, core, color="#D6604D", marker=marker, label="Core", linewidth=1.1)
            ax.xaxis.set_major_locator(MaxNLocator(integer=True))
            ax.set(xlabel="Assemblies sampled", ylabel="Expected gene families")
            ax.legend(frameon=False)
            return
        ax.bar(range(len(frequencies)), frequencies, color="#4393C3")
        ax.set(xlabel="Assemblies with a member", ylabel="Families")
        return
    counts = np.asarray(rows)
    valid = ~np.isnan(counts)
    if not valid.any():
        raise ValueError("No assessed counts in the matrix.")
    values = np.where(valid, counts > 0, np.nan) if kind == "presence-absence" else counts
    import matplotlib
    palette = matplotlib.colormaps["viridis"].with_extremes(bad="#d9d9d9")
    image = ax.imshow(values, aspect="auto", interpolation="nearest", cmap=palette, vmin=0,
                      vmax=1 if kind == "presence-absence" else max(1, np.nanmax(values)))
    ax.set_xticks(range(len(columns)), columns, rotation=90)
    ax.set_yticks(range(len(rows)), list(labels))
    scale = ax.figure.colorbar(image, ax=ax, shrink=.7)
    scale.set_label("Presence" if kind == "presence-absence" else "Loci")
    if kind == "presence-absence":
        scale.set_ticks([0, 1])
    if not valid.all():
        from matplotlib.patches import Patch
        ax.legend(handles=[Patch(color="#d9d9d9", label="Unassessed")], loc="upper left", bbox_to_anchor=(0, 1.12))


def features(ax, path, kind):
    header, rows = table(path)
    fields = ("protein", "length", "domain", "start", "end") if kind == "domains" else ("left_chr", "left_pos", "right_chr", "right_pos")
    if not set(fields).issubset(header):
        raise ValueError("Required columns: " + ", ".join(fields))
    records = [dict(zip(header, row)) for row in rows]
    if kind == "synteny":
        pairs = {(r["left_chr"], r["right_chr"]) for r in records}
        if len(pairs) != 1:
            raise ValueError("Provide one chromosome pair per dot plot.")
        left, right = pairs.pop()
        x = [int(r["left_pos"]) for r in records]
        y = [int(r["right_pos"]) for r in records]
        if min(x + y) < 0:
            raise ValueError("Genomic coordinates must be non-negative.")
        ax.scatter(x, y, s=5, c="#4393C3", edgecolors="none", rasterized=len(x) > 5000)
        ax.set(xlabel=f"{left} (bp)", ylabel=f"{right} (bp)")
        return
    from matplotlib.patches import Rectangle, Patch
    import matplotlib
    proteins = {}
    colors = {}
    for r in records:
        name, length, domain = r["protein"], int(r["length"]), r["domain"]
        start, end = int(r["start"]), int(r["end"])
        if not 1 <= start <= end <= length or (name in proteins and proteins[name][1] != length):
            raise ValueError("Inconsistent protein length or domain coordinates.")
        if name not in proteins:
            proteins[name] = (len(proteins), length)
            ax.hlines(proteins[name][0], 1, length, color="0.65", linewidth=.7)
        y = proteins[name][0]
        color = colors.setdefault(domain, matplotlib.colormaps["tab20"](len(colors) % 20))
        ax.add_patch(Rectangle((start-.5, y-.22), end-start+1, .44, color=color))
    ax.set_yticks(range(len(proteins)), proteins)
    ax.set_ylim(len(proteins)-.4, -.6)
    ax.set_xlabel("Protein position (aa)")
    ax.legend(handles=[Patch(color=c, label=d) for d, c in colors.items()], bbox_to_anchor=(1,1), loc="upper left")


def render(args):
    if not all(math.isfinite(x) and 10 <= x <= 1200 for x in (args.width_mm, args.height_mm)):
        raise ValueError("Figure dimensions must be between 10 and 1200 mm.")
    src = Path(args.input)
    out = output_path(src, args.kind, args.output)
    if out.suffix.lower() not in (".pdf", ".svg") or out.exists():
        raise ValueError("Choose a new PDF or SVG output filename.")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:
        raise ValueError('Install the figure extra with pip install "oggi[figures]".') from exc
    style = {"font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"], "font.size": 6,
             "pdf.fonttype": 42, "svg.fonttype": "none", "axes.spines.top": False, "axes.spines.right": False}
    with plt.rc_context(style):
        fig, ax = plt.subplots(figsize=(args.width_mm/25.4, args.height_mm/25.4), layout="constrained")
        try:
            if args.kind == "gene-tree":
                from Bio import Phylo
                tree = Phylo.read(src, "newick")
                Phylo.draw(tree, axes=ax, do_show=False, label_func=lambda c: c.name if c.is_terminal() else None)
                ax.set(ylabel="", xlabel="Branch length" if any(c.branch_length for c in tree.find_clades()) else "Tree depth")
                ax.set_yticks([])
            elif args.kind in ("domains", "synteny"):
                features(ax, src, args.kind)
            else:
                matrix_plot(ax, src, args.kind)
            from io import BytesIO
            content = BytesIO()
            fig.savefig(content, format=out.suffix[1:].lower())
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as dst:
                dst.write(content.getbuffer())
        finally:
            plt.close(fig)
    print(out)

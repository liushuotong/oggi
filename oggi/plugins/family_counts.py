"""Build a labeled family-by-assembly matrix from completed oggi outputs."""
import csv
from collections import Counter
from pathlib import Path


def add_parser(sp):
    parser = sp.add_parser("family-counts", help="convert family members or a full clustering partition to a locus-count matrix")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--members", help="headerless gene_to_assembly.tsv from identify")
    source.add_argument("--clusters", help="assignment table containing gene_ID, assembly_ID and cluster_ID or ogg_cluster")
    parser.add_argument("--label", default="Family", help="row name for a single family")
    parser.add_argument("--assessed-manifest", help="assembly manifest from the completed analysis; includes assessed zero-hit assemblies")
    parser.add_argument("--panel-manifest", help="all assemblies in display order; those outside --assessed-manifest receive NA")
    parser.add_argument("-o", "--output", required=True, help="new tab-separated count matrix for figure or TBtools")
    parser.set_defaults(func=run)
    return parser


def membership_rows(path, clustered, label):
    with path.open(encoding="utf-8-sig", newline="") as src:
        if clustered:
            reader = csv.DictReader(src, delimiter="\t")
            fields = reader.fieldnames or []
            cluster = next((k for k in ("cluster_ID", "ogg_cluster") if k in fields), None)
            if not cluster or not {"gene_ID", "assembly_ID"}.issubset(fields):
                raise ValueError("Expected gene_ID, assembly_ID and cluster_ID or ogg_cluster.")
            for row in reader:
                yield row["gene_ID"], row["assembly_ID"], row[cluster]
        else:
            for i, row in enumerate(csv.reader(src, delimiter="\t"), 1):
                if len(row) != 2:
                    raise ValueError(f"Expected a gene and assembly on line {i}.")
                yield row[0], row[1], label


def _assemblies(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src, delimiter="\t")
        if "assembly" not in (reader.fieldnames or []):
            raise ValueError(f"Expected an assembly column in {path}.")
        columns = [row["assembly"] for row in reader]
    if not columns or not all(columns) or len(columns) != len(set(columns)):
        raise ValueError(f"Expected unique, nonempty assembly IDs in {path}.")
    return columns


def run(args):
    clustered = args.clusters is not None
    path = Path(args.clusters or args.members)
    counts = {} if clustered else {args.label: Counter()}
    assemblies = set()
    seen = set()
    for gene, assembly, group in membership_rows(path, clustered, args.label):
        if not all((gene, assembly, group)):
            raise ValueError("Missing gene, assembly or group identifier.")
        if (assembly, gene) in seen:
            raise ValueError(f"Repeated locus in the assignment table: {assembly} / {gene}")
        seen.add((assembly, gene))
        counts.setdefault(group, Counter())[assembly] += 1
        assemblies.add(assembly)
    columns = _assemblies(args.assessed_manifest) if args.assessed_manifest else sorted(assemblies)
    assessed = set(columns)
    if not assemblies.issubset(assessed):
        raise ValueError("The assessed manifest must name each observed assembly.")
    if getattr(args, "panel_manifest", None):
        if not args.assessed_manifest:
            raise ValueError("--panel-manifest requires --assessed-manifest to distinguish zero from NA.")
        columns = _assemblies(args.panel_manifest)
        if not assessed.issubset(columns):
            raise ValueError("The panel must include all assessed assemblies.")
    if not columns or not counts:
        raise ValueError("No assessed assemblies or family assignments available.")
    dest = Path(args.output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["Family", *columns])
        for group in sorted(counts):
            writer.writerow([group, *(counts[group][a] if a in assessed else "NA" for a in columns)])
    print(f"{len(counts)} family rows, {len(columns)} assembly columns, {len(seen)} assigned loci in {dest}")

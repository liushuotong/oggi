"""CLI for local and all-vs-all synteny analysis."""
import os

from ..inputs import load_manifest


def add_subcoli_parser(sp):
    p = sp.add_parser(
        "subcoli",
        help="sub-collinearity: +/-UP/DOWN windows around family members -> "
             "all-vs-all -> collinear-block check for known gene pairs")
    p.add_argument("--manifest", required=True,
                   help="assembly_manifest.tsv from reduce")
    p.add_argument("--id-table", required=True,
                   help="gene_to_assembly.tsv from identify")
    p.add_argument("-o", "--output", required=True, help="output prefix")
    p.add_argument("--blast", default=None,
                   help="precomputed window blastp (skip the diamond step)")
    p.add_argument("-U", "--up", type=int, default=10, help="upstream genes")
    p.add_argument("-D", "--down", type=int, default=10, help="downstream genes")
    p.add_argument("-e", "--evalue", type=float, default=1e-5)
    p.add_argument("--pvalue", type=float, default=0.2,
                   help="max block pvalue to call a pair collinear")
    p.add_argument("--max-pairs", type=int, default=None,
                   help="limit number of tested known pairs (debug)")
    p.add_argument("--backend", choices=("auto", "python", "rust"), default="auto",
                   help="subcoli engine: auto uses a prebuilt Rust library when available; "
                        "python retains the reference implementation")
    p.add_argument("-t", "--threads", type=int, default=8)
    p.set_defaults(func=run_subcoli)
    return p


def run_subcoli(args):
    from oggi.synteny import pairs as sci
    from oggi.synteny import windows as scp
    from oggi.family.identifiers import prepare_gene_inputs

    # Resolve before expensive input preparation or DIAMOND execution.
    backend = sci.coli.resolve_backend(getattr(args, "backend", "auto"))

    rows = prepare_gene_inputs(
        load_manifest(args.manifest),
        os.path.join(os.path.dirname(os.path.abspath(args.manifest)), ".oggi_unique_ids"))
    pep_of = {r["assembly"]: r["pep"] for r in rows}
    bed_of = {r["assembly"]: r["bed"] for r in rows}
    gene_to_assembly = {}
    with open(args.id_table) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            g, a = line.split("\t")
            gene_to_assembly[g] = a

    ids = sorted(gene_to_assembly)
    assembly_file_dict = [[r["assembly"], r["pep"]] for r in rows]
    identification_result = {0: ids,
                             1: [pep_of[gene_to_assembly[g]] for g in ids]}

    # step 1: window extraction + all-vs-all (may skip diamond with --blast)
    if args.blast:
        blastp_out = args.blast
        print("use precomputed blastp: %s" % blastp_out)
    else:
        blastp_out, window_ids = scp.seq_BLASTP_for_collinearity(
            assembly_file_dict=assembly_file_dict,
            evalue_blastp=args.evalue,
            gene_family_seq=args.output + ".window.fa",
            UP=args.up, DOWN=args.down,
            identification_result=identification_result,
            cpu=args.threads,
            bed_of={v: bed_of[k] for k, v in pep_of.items()})
        print("window blastp: %s (%d window genes)"
              % (blastp_out, len(window_ids)))

    # step 2: batch-test whether known gene pairs (cross-assembly family
    #         members with a direct blast hit) lie inside collinear blocks;
    #         also export all significant collinear anchor pairs and keep a
    #         raw wgdi/MCScanX-style block file for inspection
    pairs_tsv = args.output + ".collinear_pairs.tsv"
    blocks_tsv = args.output + ".collinearity.raw.txt"
    pairs = sci.batch_member_pair_collinearity(
        rows, gene_to_assembly, blastp_out,
        up=args.up, down=args.down, evalue=args.evalue,
        pvalue_accept=args.pvalue, max_pairs=args.max_pairs,
        pairs_out=pairs_tsv, blocks_out=blocks_tsv, backend=backend)
    out_tsv = args.output + ".known_pairs.collinearity.tsv"
    pairs.to_csv(out_tsv, sep="\t", index=False)
    print("subcoli done: %d known pairs tested, %d in collinear blocks -> %s"
          % (len(pairs),
             int(pairs["in_collinear_block"].sum()) if len(pairs) else 0,
             out_tsv))
    print("raw collinear blocks (inspect me): %s" % blocks_tsv)
    print("collinear pairs (for cluster): %s" % pairs_tsv)


def add_mcscanx_parser(sp):
    p = sp.add_parser(
        "mcscanx", help="run MCScanX all-vs-all (bed->gff, diamond, MCScanX)")
    p.add_argument("--gff-dir", required=True,
                   help="directory of per-assembly gff3 files")
    p.add_argument("--genome-dir", required=True,
                   help="directory of per-assembly genome fasta files")
    p.add_argument("--max-hit", type=int, default=10)
    p.add_argument("--fast", action="store_true", help="use the Rust GFF and sequence tools")
    p.add_argument("-e", "--evalue", type=float, default=1e-5)
    p.set_defaults(func=run_mcscanx)
    return p


def run_mcscanx(args):
    from oggi.synteny import mcscanx as mca
    from oggi.preprocessing.reduce import prefer_native_preprocessing
    mca.run_mcscanx(args.gff_dir, args.genome_dir, args.max_hit, args.evalue,
                    fast=args.fast or prefer_native_preprocessing())

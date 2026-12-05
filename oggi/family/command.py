"""CLI for target-family identification."""
import os

from ..inputs import _stem, load_manifest


def add_identify_parser(sp):
    p = sp.add_parser("identify",
                      help="identify gene-family members per assembly (HMM + diamond)")
    p.add_argument("--manifest", required=True,
                   help="assembly_manifest.tsv from reduce")
    p.add_argument("--hmm", required=True,
                   help="HMM profiles, comma-separated paths")
    p.add_argument("--ref", required=True,
                   help="reference family sequences, comma-separated fasta paths")
    p.add_argument("-o", "--output", required=True,
                   help="output DIRECTORY (per-assembly .hmm/.blastp, "
                        "gene_family.fa, gene_to_assembly.tsv)")
    p.add_argument("-E", "--evalue-hmm", type=float, default=1e-5)
    p.add_argument("-e", "--evalue-blastp", type=float, default=1e-5)
    p.add_argument("-t", "--threads", type=int, default=8)
    p.set_defaults(func=run_identify)
    return p


def run_identify(args):
    from oggi.family import identification as gfi

    rows = load_manifest(args.manifest)
    assembly_file_dict = [[r["assembly"], r["pep"]] for r in rows]
    hmm_dict = [[_stem(h), h] for h in args.hmm.split(",")]
    ref_seq_dict = [[_stem(r), r] for r in args.ref.split(",")]

    # gfi.main_identification -> ({gene: assembly}, set of genes, fasta path)
    # writes <output_dir>/gene_to_assembly.tsv and gene_family.fa
    gene_to_assembly, ids, seq_path = gfi.main_identification(
        assembly_file_dict, hmm_dict, ref_seq_dict,
        args.evalue_hmm, args.evalue_blastp,
        args.output, args.threads,
        bed_by_assembly={r["assembly"]: r["bed"] for r in rows},
        input_cache_dir=os.path.join(os.path.dirname(os.path.abspath(args.manifest)),
                                     ".oggi_unique_ids"))

    print("identify done: %d genes from %d assemblies -> %s"
          % (len(ids), len(rows), args.output))
    print("family fasta : %s" % seq_path)
    print("gene map     : %s/gene_to_assembly.tsv" % args.output)

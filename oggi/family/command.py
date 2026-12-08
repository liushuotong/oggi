"""CLI for target-family identification."""
import csv
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..inputs import _stem, load_manifest


def add_identify_parser(sp):
    p = sp.add_parser("identify",
                      help="identify gene-family members per assembly (HMM + diamond)")
    p.add_argument("--manifest", required=True,
                   help="assembly_manifest.tsv from reduce")
    p.add_argument("--hmm", required=True,
                   help="HMM profiles, comma-separated paths")
    p.add_argument("--ref",
                   help="optional BLASTP support; comma-separated reference FASTAs, hits to any query within a FASTA count")
    p.add_argument("--require-reference", action="store_true",
                   help="also require a BLASTP hit to every reference file (historical intersection rule)")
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
    require_reference = getattr(args, "require_reference", False)
    if require_reference and not args.ref:
        raise ValueError("--require-reference needs --ref")
    ref_seq_dict = [[_stem(r), r] for r in args.ref.split(",")] if args.ref else []

    # gfi.main_identification -> ({gene: assembly}, set of genes, fasta path)
    # writes <output_dir>/gene_to_assembly.tsv and gene_family.fa
    folder = Path(args.output)
    folder.mkdir(parents=True, exist_ok=True)
    summaries = []
    with NamedTemporaryFile(dir=folder, delete=False, mode="w", newline="", encoding="utf-8") as tmp:
        path = Path(tmp.name)
    try:
        with path.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
            writer.writerow(["assembly", "locus", "profile_pass", "reference_files_hit", "reference_files_tested", "selected", "rule", "input_locus"])
            gene_to_assembly, ids, seq_path = gfi.main_identification(
                assembly_file_dict, hmm_dict, ref_seq_dict,
                args.evalue_hmm, args.evalue_blastp,
                args.output, args.threads,
                bed_by_assembly={r["assembly"]: r["bed"] for r in rows},
                input_cache_dir=os.path.join(os.path.dirname(os.path.abspath(args.manifest)),
                                             ".oggi_unique_ids"),
                require_reference=require_reference, evidence=writer, summaries=summaries)
        path.replace(folder / "locus_evidence.tsv")
        report = dict(rule="intersection" if require_reference else "profile", profile_files=[p for _,p in hmm_dict],
                      reference_files=[p for _,p in ref_seq_dict], evalue_hmm=args.evalue_hmm,
                      evalue_blastp=args.evalue_blastp, assemblies=summaries)
        path.write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
        path.replace(folder / "reference_support.json")
    finally:
        path.unlink(missing_ok=True)

    print("identify done: %d genes from %d assemblies -> %s"
          % (len(ids), len(rows), args.output))
    print("family fasta : %s" % seq_path)
    print("gene map     : %s/gene_to_assembly.tsv" % args.output)

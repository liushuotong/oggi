import os
import shutil
import subprocess
import tempfile
import pandas as pd
from oggi.preprocessing import agat as pre
from oggi.family.identifiers import prepare_gene_inputs


def _pair_prefix(file_1, file_2):
    """Build a consistent basename prefix from the directory/stems of the
    two files (used for both .gff and .blast so they share the same base)."""
    d = os.path.dirname(file_1)
    n1 = os.path.splitext(os.path.basename(file_1))[0]
    n2 = os.path.splitext(os.path.basename(file_2))[0]
    return os.path.join(d, n1 + "_" + n2)


def bed_to_gff_for_mcscanx(bed_file_1, bed_file_2, *, out_prefix=None):
    """Two AGAT beds (chr,start,end,gene_id) -> MCScanX input gff:
    chr<TAB>gene_id<TAB>start<TAB>end. Returns the written gff path."""
    frames = []
    for index, bed in enumerate((bed_file_1, bed_file_2)):
        df = pd.read_csv(bed, sep="\t", header=None, comment="#", dtype=str, keep_default_na=False)
        if df.shape[1] < 4:
            raise ValueError("bed needs at least 4 columns: %s" % bed)
        frame = df.iloc[:, [0, 3, 1, 2]].copy()
        frame[0] = ("aa" if index == 0 else "bb") + "_" + frame[0].astype(str)
        frames.append(frame)
    df = pd.concat(frames, ignore_index=True)
    df.columns = ["chr", "gene_id", "start", "end"]
    if df["gene_id"].eq("").any() or df["gene_id"].duplicated().any():
        raise ValueError("MCScanX needs nonempty, globally unique BED gene IDs.")
    path_gff = (out_prefix or _pair_prefix(bed_file_1, bed_file_2)) + ".gff"
    df.to_csv(path_gff, sep="\t", index=False, header=False, mode="x")
    return path_gff


def mcscanx_BLASTP(seq_1, seq_2, max_seq_hit=10, evalue=1e-5, out_prefix=None):
    """diamond: db=seq_1, query=seq_2 -> <out_prefix>.blast (outfmt6).

    When out_prefix is omitted it is derived from the two file names so that
    it matches the gff prefix of bed_to_gff_for_mcscanx (this requires the
    pep and bed files to share the same basename, i.e. the same batch of
    `oggi reduce` outputs)."""
    if shutil.which("diamond") is None:
        raise FileNotFoundError("diamond not in PATH")
    if out_prefix is None:
        out_prefix = _pair_prefix(seq_1, seq_2)
    # Do not write beside input proteomes or retain one database per pair.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out_prefix) or ".") as work:
        db = os.path.join(work, "proteins.dmnd")
        subprocess.run(["diamond", "makedb", "--in", seq_1, "--db", db],
                       check=True)
        subprocess.run(["diamond", "blastp", "--db", db, "--query", seq_2,
                        "--out", out_prefix + ".blast", "--outfmt", "6",
                        "--max-target-seqs", str(max_seq_hit),
                        "--evalue", str(evalue)], check=True)
    return out_prefix + ".blast"


def run_mcscanx_pair(prefix, dup_classifier=False):
    """Run MCScanX <prefix>; <prefix>.gff and <prefix>.blast must exist."""
    if shutil.which("MCScanX") is None:
        raise FileNotFoundError("MCScanX not in PATH")
    subprocess.run(["MCScanX", prefix], check=True)
    if dup_classifier:
        if shutil.which("Duplicate_gene_classifier") is None:
            raise FileNotFoundError("Duplicate_gene_classifier not in PATH")
        subprocess.run(["Duplicate_gene_classifier", prefix], check=True)


def _match_stems(gff3_folder, genome_folder):
    """Match gff and genome files by basename;
    returns [(stem, gff, genome)]."""
    gff_by = {os.path.splitext(f)[0]: os.path.join(gff3_folder, f)
              for f in os.listdir(gff3_folder)
              if os.path.splitext(f)[1].lower() in (".gff", ".gff3")}
    gen_by = {os.path.splitext(f)[0]: os.path.join(genome_folder, f)
              for f in os.listdir(genome_folder)
              if os.path.splitext(f)[1].lower() in
              (".fa", ".fasta", ".fna", ".fas")}
    stems = sorted(set(gff_by) & set(gen_by))
    if len(stems) < 2:
        raise ValueError("need >= 2 assemblies with both gff and genome fasta")
    return [(s, gff_by[s], gen_by[s]) for s in stems]


def run_mcscanx(gff3_folder, genome_folder, max_seq_hit=10, evalue=1e-5,
                dup_classifier=False, verbose=True, fast=False):
    """Run AGAT -> gff -> blastp -> MCScanX for every assembly pair a < b.

    Each pair has its own numbered directory under mcscanx_pairs.
    Returns (assembly names, prefixes that were run)."""
    matched = _match_stems(gff3_folder, genome_folder)
    stems = [m[0] for m in matched]
    # Both preprocessors write assembly files in the working directory.
    suffixes = (".gff", ".pep", ".bed") if fast else (".gff", ".cds", ".pep", ".bed", ".wrapped.fa")
    for stem in stems:
        if any(os.path.lexists(stem + ext) for ext in suffixes):
            raise FileExistsError("Choose an empty working folder for MCScanX outputs: " + stem)

    # 1) run AGAT once per assembly and cache pep/bed
    inputs = []
    if fast:
        from oggi.preprocessing.reduce import require_reduce_rs_engine, _run_reduce_fast
        engine = require_reduce_rs_engine()
    pair_root = "mcscanx_pairs"
    os.mkdir(pair_root)
    for stem, gff, genome in matched:
        if verbose:
            print("%s preprocess: %s" % ("Rust" if fast else "AGAT", stem))
        if fast:
            gff_out, pep, bed = (stem + ext for ext in (".gff", ".pep", ".bed"))
            _run_reduce_fast(engine, gff_out, (gff, genome, pep), bed)
        else:
            _, _, pep, bed = pre.sub_collinearity_gff_process(gff, genome)
        inputs.append({"assembly": stem, "pep": pep, "bed": bed})

    # The same locus ID in two assemblies would collapse into a single MCScanX gene.
    rows = prepare_gene_inputs(inputs, ".oggi_unique_ids")
    processed = {r["assembly"]: (r["pep"], r["bed"]) for r in rows}
    prefixes = []
    for ia in range(len(stems)):
        for ib in range(ia + 1, len(stems)):
            a, b = stems[ia], stems[ib]
            pep_a, bed_a = processed[a]
            pep_b, bed_b = processed[b]

            # Assembly names may contain underscores. A_B/C and A/B_C must
            # never share a prefix, even with an assembly named A_B_C.
            pair_dir = os.path.join(pair_root, f"{ia + 1}_{ib + 1}")
            os.mkdir(pair_dir)
            prefix = os.path.join(pair_dir, f"{a}_{b}")
            if verbose:
                print("MCScanX pair: %s vs %s -> %s" % (a, b, prefix))

            bed_to_gff_for_mcscanx(bed_a, bed_b, out_prefix=prefix)
            mcscanx_BLASTP(pep_a, pep_b, max_seq_hit=max_seq_hit,
                           evalue=evalue, out_prefix=prefix)
            run_mcscanx_pair(prefix, dup_classifier=dup_classifier)
            prefixes.append(prefix)

    return stems, prefixes

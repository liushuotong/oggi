import os
from Bio import SeqIO
import subprocess
import shutil


def identification_caculation(hmm_dict, ref_seq_dict, evalue_hmm,
                              evalue_blastp, seq_file, output_dir, assembly,
                              cpu, *, require_reference=False, evidence=None, input_prefix=""):
    """Run hmmsearch + diamond blastp for ONE assembly.

    Intermediate files are written into output_dir with the assembly name:
        <assembly>.hmm        (hmmsearch --tblout, one profile assumed)
        <assembly>.<profile>.hmm    (when >1 HMM profiles)
        <assembly>.blastp     (diamond outfmt6, one reference assumed)
        <assembly>.<ref>.blastp     (when >1 reference files)
    Each supplied profile file is required. Reference hits provide supporting evidence by default.
    """
    os.makedirs(output_dir, exist_ok=True)
    hits = None
    for i in range(len(hmm_dict)):
        name = hmm_dict[i][0]
        suffix = "" if len(hmm_dict) == 1 else "." + name
        tbl = os.path.join(output_dir, "%s%s.hmm" % (assembly, suffix))
        if os.name == "nt" and shutil.which("hmmsearch") is None:
            from pyhmmer import easel, hmmer, plan7
            with plan7.HMMFile(hmm_dict[i][1]) as models, easel.SequenceFile(
                    seq_file, digital=True, alphabet=easel.Alphabet.amino()) as targets, open(tbl, "wb") as out:
                for result in hmmer.hmmsearch(models, targets, cpus=cpu, E=evalue_hmm):
                    result.write(out, format="targets")
        else:
            subprocess.run(["hmmsearch", "--cpu", str(cpu), "--tblout", tbl,
                        "--noali", "-E", str(evalue_hmm),
                        hmm_dict[i][1], seq_file], check=True)
        s = hmm_results_process(tbl)
        hits = s if hits is None else (hits & s)

    if ref_seq_dict:
        subprocess.run(["diamond", "makedb", "--in", seq_file,
                    "--db", seq_file + ".dmnd",
                    "--threads", str(cpu)], check=True)
    domain_hits = hits or set()
    ref_hits = []
    for i in range(len(ref_seq_dict)):
        name = ref_seq_dict[i][0]
        suffix = "" if len(ref_seq_dict) == 1 else "." + name
        out = os.path.join(output_dir, "%s%s.blastp" % (assembly, suffix))
        # note: diamond option is -d/--db, --query, --out, --evalue,
        # --threads (single-dash -db/-evalue etc. are not accepted)
        subprocess.run(["diamond", "blastp",
                        "--db", seq_file + ".dmnd",
                        "--query", ref_seq_dict[i][1],
                        "--out", out,
                        "--evalue", str(evalue_blastp),
                        "--threads", str(cpu),
                        "--max-target-seqs", "0"], check=True)
        s = blastp_results_process(out)
        ref_hits.append(s)
    selected = domain_hits.intersection(*ref_hits) if require_reference else domain_hits
    if evidence is not None:
        with open(seq_file) as handle:
            for record in SeqIO.parse(handle, "fasta"):
                locus = record.id
                evidence.writerow([assembly, locus, int(locus in domain_hits),
                                   sum(locus in ids for ids in ref_hits), len(ref_hits),
                                   int(locus in selected), "intersection" if require_reference else "profile",
                                   locus.removeprefix(input_prefix)])
    return selected


def hmm_results_process(hmm_path):
    """Parse an hmmsearch --tblout file.

    NOTE: tblout columns are aligned with SPACES (not tab-separated), so
    the target sequence ID is the first whitespace-delimited token of
    every data row; '#' lines and blank lines are skipped.
    """
    targets = set()
    with open(hmm_path, "r") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            targets.add(line.split()[0])
    return targets


def blastp_results_process(blastp_path):
    """Parse a diamond blastp outfmt6 file (query=ref, db=assembly).

    The assembly gene is the second whitespace-delimited field (sseqid);
    the first field (qseqid) is the reference sequence ID.
    """
    subjects = set()
    with open(blastp_path, "r") as fh:
        for line in fh:
            if not line.strip():
                continue
            fields = line.split()
            if len(fields) > 1:
                subjects.add(fields[1])
    return subjects


def identification_extract_seq(id, seq_file, output_file):
    with open(output_file, "w") as out_f, open(seq_file) as seq_f:
        for rec in SeqIO.parse(seq_f, "fasta"):
            if rec.id in id:
                SeqIO.write(rec, out_f, "fasta")


def main_identification(assembly_file_dict, hmm_dict, ref_seq_dict,
                        evalue_hmm, evalue_blastp, output_dir, cpu,
                        bed_by_assembly=None, input_cache_dir=None, *, require_reference=False, evidence=None, summaries=None):
    """Identify family members per assembly.

    Args:
        assembly_file_dict: [[assembly_name, pep_fasta], ...]
        output_dir: directory for ALL outputs of this analysis:
            <assembly>.hmm / <assembly>.blastp   (per-assembly search hits)
            <assembly>.family.fa                 (per-assembly members, removed
                                                  after merging)
            gene_family.fa                       (all members concatenated)
            gene_to_assembly.tsv                 (final result table)
        bed_by_assembly: optional assembly -> BED path mapping. Matching BED
            files next to proteins are inferred when this mapping is omitted.
        input_cache_dir: shared directory for automatically prefixed input
            copies. All input protein IDs are checked before running searches;
            globally unique inputs keep their original IDs and paths.
    Returns:
        (gene_to_assembly, sorted_id, family_fasta)
        gene_to_assembly: {gene_ID: assembly}
        sorted_id: set of all member gene IDs
        family_fasta: path of gene_family.fa
    """
    from oggi.family.identifiers import prepare_gene_inputs
    rows = []
    for assembly, pep in assembly_file_dict:
        row = {"assembly": assembly, "pep": pep}
        if bed_by_assembly is not None:
            row["bed"] = bed_by_assembly[assembly]
        else:
            bed = os.path.splitext(pep)[0] + ".bed"
            if os.path.isfile(bed):
                row["bed"] = bed
        rows.append(row)
    original_peps = {r["assembly"]:r["pep"] for r in rows}
    rows = prepare_gene_inputs(rows, input_cache_dir or os.path.join(output_dir, ".oggi_unique_ids"))
    assembly_file_dict = [[row["assembly"], row["pep"]] for row in rows]
    os.makedirs(output_dir, exist_ok=True)
    gene_to_assembly = {}
    sorted_id = set()
    family_parts = []

    for i in range(len(assembly_file_dict)):
        assembly_name = assembly_file_dict[i][0]
        assembly_fasta = assembly_file_dict[i][1]
        selection = {"require_reference": require_reference, "evidence": evidence} if require_reference or evidence is not None else {}
        if evidence is not None and assembly_fasta != original_peps[assembly_name]:
            selection["input_prefix"] = assembly_name + "_"
        ids = identification_caculation(hmm_dict, ref_seq_dict,
                                        evalue_hmm, evalue_blastp,
                                        assembly_fasta, output_dir,
                                        assembly_name, cpu, **selection)
        if summaries is not None:
            from .reference_support import summarize
            summaries.append(summarize(assembly_name, hmm_dict, ref_seq_dict, output_dir, ids))
        if not ids:
            print("WARNING: assembly %s: no genes identified" % assembly_name)
            continue
        for gene_id in ids:
            if gene_id in gene_to_assembly:
                raise ValueError('gene ID occurs in multiple input assemblies: ' + gene_id)
            gene_to_assembly[gene_id] = assembly_name
        part = os.path.join(output_dir, "%s.family.fa" % assembly_name)
        identification_extract_seq(ids, assembly_fasta, part)
        family_parts.append(part)
        sorted_id |= ids

    if not sorted_id:
        raise ValueError('no family genes identified in any assembly; inspect profile hits, selection rule and thresholds')
    family_fasta = os.path.join(output_dir, "gene_family.fa")
    with open(family_fasta, "w") as out:
        for part in family_parts:
            with open(part) as f:
                out.write(f.read())
            os.remove(part)

    # final result table
    gene_table = os.path.join(output_dir, "gene_to_assembly.tsv")
    with open(gene_table, "w") as out:
        for g in sorted(gene_to_assembly):
            out.write("%s\t%s\n" % (g, gene_to_assembly[g]))

    return gene_to_assembly, sorted_id, family_fasta

"""Describe the contribution of individual query proteins to a family search."""
from collections import Counter
from pathlib import Path

from Bio import SeqIO


def summarize(assembly, profiles, references, folder, selected):
    from .identification import hmm_results_process

    folder = Path(folder)
    profile_hits = []
    for name, _ in profiles:
        stem = assembly if len(profiles) == 1 else f"{assembly}.{name}"
        profile_hits.append(hmm_results_process(folder / (stem + ".hmm")))
    domain = set.intersection(*profile_hits)
    queries = []
    for name, fasta in references:
        stem = assembly if len(references) == 1 else f"{assembly}.{name}"
        with open(fasta) as src:
            hits = {}
            for rec in SeqIO.parse(src, "fasta"):
                if rec.id in hits:
                    raise ValueError(f"Duplicate BLASTP query ID {rec.id} in {fasta}")
                hits[rec.id] = set()
        with (folder / (stem + ".blastp")).open() as src:
            for line in src:
                if line.strip():
                    query, subject = line.split()[:2]
                    hits[query].add(subject)
        queries.extend((str(fasta), name, ids) for name, ids in hits.items())
    frequency = Counter(locus for _, _, ids in queries for locus in ids)
    supported = set(frequency)
    tiers = {"both": domain & supported, "profile_only": domain-supported, "blastp_only": supported-domain}
    panel = []
    for fasta, name, hits in queries:
        unique = {locus for locus in hits if frequency[locus] == 1}
        panel.append(dict(query=name, source=fasta, hits=len(hits), profile_supported=len(hits & domain),
                          exclusive_hits=len(unique), exclusive_with_profile=len(unique & domain),
                          exclusive_loci=sorted(unique), exclusive_loci_with_profile=sorted(unique & domain)))
    return dict(assembly=assembly, selected=len(selected), reference_queries=len(queries),
                tier_counts={k:len(v) for k,v in tiers.items()}, queries=panel,
                tiers={k:sorted(v) for k,v in tiers.items()})

"""Compose the family, phylogeny and combined oggi workflows."""
import argparse
from pathlib import Path

from .plan import parse, step

KINDS = ("family", "phylogeny", "combined")


def is_template(text):
    """Reserve the original command syntax for the offline recipe parser."""
    words = text.split(maxsplit=1)
    return bool(words) and (words[0].startswith("-") or (
        words[0] in KINDS and (len(words) == 1 or words[1].startswith("-"))))


def recipe(words):
    p = argparse.ArgumentParser(prog="/workflow", add_help=False)
    p.add_argument("kind", choices=KINDS)
    p.add_argument("--manifest")
    p.add_argument("--gff-dir")
    p.add_argument("--genome-dir")
    p.add_argument("--hmm")
    p.add_argument("--ref")
    p.add_argument("--lineage")
    p.add_argument("--offline", action="store_true", help="use only the local BUSCO dataset")
    p.add_argument("--tree-method", choices=("iqtree", "fasttree"))
    p.add_argument("--fast", action="store_true")
    p.add_argument("-t", "--threads", type=int, default=1)
    p.add_argument("-o", "--output", required=True)
    a = parse(p, words)
    if a.threads < 1:
        raise ValueError("threads must be positive")
    if a.kind == "family" and (a.offline or a.tree_method):
        raise ValueError("--offline and --tree-method require a phylogeny or combined workflow.")
    out = Path(a.output)
    family = out / "family"
    synteny = out / "synteny"
    busco = out / "busco"
    phylo = out / "species_tree"
    cluster = out / "cluster"
    tree = phylo / "05_astral/species_tree.treefile"
    threads = ["-t", str(a.threads)]
    steps = []
    if a.manifest:
        if a.gff_dir or a.genome_dir or a.fast:
            raise ValueError("Use an existing manifest or supply inputs for reduce.")
        manifest = a.manifest
    else:
        if not a.gff_dir or not a.genome_dir:
            raise ValueError("Supply --manifest or both --gff-dir and --genome-dir.")
        prepared = out / "processed"
        manifest = prepared / "assembly_manifest.tsv"
        args = ["--gff-dir", a.gff_dir, "--genome-dir", a.genome_dir, "-o", prepared]
        steps.append(step("reduce", args + (["--fast"] if a.fast else []),
                          [a.gff_dir, a.genome_dir], [manifest]))
    if a.kind in ("family", "combined"):
        if not a.hmm:
            raise ValueError("Family identification needs --hmm.")
        mapping, fasta = family / "gene_to_assembly.tsv", family / "gene_family.fa"
        pairs = str(synteny) + ".collinear_pairs.tsv"
        steps.extend([
            step("identify", ["--manifest", manifest, "--hmm", a.hmm, *(["--ref", a.ref] if a.ref else []), "-o", family, *threads],
                 [manifest, *a.hmm.split(","), *(a.ref.split(",") if a.ref else [])], [mapping, fasta]),
            step("subcoli", ["--manifest", manifest, "--id-table", mapping, "-o", synteny, *threads],
                 [manifest, mapping], [pairs, str(synteny) + ".known_pairs.collinearity.tsv"]),
        ])
    if a.kind in ("phylogeny", "combined"):
        if not a.lineage:
            raise ValueError("BUSCO needs --lineage (a versioned dataset or local dataset path).")
        bm = busco / "busco_manifest.tsv"
        steps.extend([
            step("busco", ["--manifest", manifest, "-m", "proteins", "-l", a.lineage, "-o", busco,
                           *(["--offline"] if a.offline else []), *threads],
                 [manifest], [bm]),
            step("species-tree", ["--manifest", bm, "-o", phylo,
                                  *(["--tree-method", a.tree_method] if a.tree_method else []), *threads], [bm], [tree]),
        ])
    if a.kind in ("family", "combined"):
        args = ["-i", fasta, "--gene-map", mapping, "--collinear-pairs", pairs, "-M", "auto", "-o", cluster, *threads]
        inputs = [fasta, mapping, pairs]
        if a.kind == "combined":
            args.extend(["--species-tree", tree])
            inputs.append(tree)
        steps.append(step("cluster", args, inputs, [cluster / "selection.json"]))
    return steps

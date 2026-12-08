"""Short method notes available to Python callers."""

STAGES = {
    "diamond": "01_member_identification",
    "hmmer": "01_member_identification",
    "iqtree-fasttree": "02_evolution_classification",
    "mafft": "02_evolution_classification",
    "mcscanx": "03_structure_genomic_position",
    "meme": "custom",
}


_NOTES = {
    "diamond": (
        "# DIAMOND\n\n"
        "Build a protein database with diamond makedb and run diamond blastp with reference "
        "queries. Retain query and subject identifiers and the hit statistics. The native oggi "
        "identify workflow selects profile hits and records reference support; --require-reference requests an intersection."
    ),
    "hmmer": (
        "# HMMER\n\n"
        "Build a profile from an alignment with hmmbuild. Search proteins with hmmsearch, or "
        "scan proteins against a pressed profile database with hmmscan. Keep the tabular hits "
        "for domain or family-level interpretation."
    ),
    "iqtree-fasttree": (
        "# IQ-TREE and FastTree\n\n"
        "Infer a gene tree from aligned family sequences with iqtree or FastTree. FastTree "
        "writes Newick to stdout. oggi species-tree summarizes BUSCO marker trees across "
        "assemblies."
    ),
    "mafft": (
        "# MAFFT\n\n"
        "Align the selected family proteins with mafft --auto. Save stdout as aligned FASTA for "
        "gene-tree inference."
    ),
    "mcscanx": (
        "# MCScanX\n\n"
        "Use MCScanX PREFIX with the matching PREFIX.gff and PREFIX.blast files. Inspect "
        "PREFIX.collinearity for blocks and anchors. Use oggi mcscanx for the oggi all-vs-all "
        "preparation workflow."
    ),
    "meme": (
        "# MEME\n\n"
        "Run meme on a FASTA of candidate family proteins to discover recurring motifs. Select "
        "protein mode, the occurrence model and the number of motifs for the analysis."
    ),
}


def guidance(skill):
    return _NOTES[skill]

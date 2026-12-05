"""Load a method guide on demand from the bundled analysis specifications."""
from importlib.resources import files

STAGES = {
    "diamond": "01_member_identification",
    "hmmer": "01_member_identification",
    "iqtree-fasttree": "02_evolution_classification",
    "mafft": "02_evolution_classification",
    "mcscanx": "03_structure_genomic_position",
    "meme": "custom",
}


def guidance(skill):
    return files("oggi.agents").joinpath(
        "specs", "analysis", "skills", STAGES[skill], skill, f"{skill}.skill.md"
    ).read_text(encoding="utf-8").strip()

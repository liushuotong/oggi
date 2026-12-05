"""Compatibility import for oggi.phylogeny.species_tree."""
import sys
from oggi.phylogeny import species_tree as _module

if __name__ == "__main__":
    _module.run_species_tree_cli()
else:
    sys.modules[__name__] = _module

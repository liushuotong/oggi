"""Compatibility import for oggi.phylogeny.busco."""
import sys
from oggi.phylogeny import busco as _module

if __name__ == "__main__":
    _module.run_busco_cli()
else:
    sys.modules[__name__] = _module

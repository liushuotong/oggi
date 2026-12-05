"""Compatibility import for oggi.clustering.mmseqs."""
import sys
from oggi.clustering import mmseqs as _module

if __name__ == "__main__":
    _module.run_mmseqs_cli()
else:
    sys.modules[__name__] = _module

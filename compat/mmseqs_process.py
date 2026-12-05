"""Compatibility import for oggi.tools.mmseqs."""
import sys
from oggi.tools import mmseqs as _module

if __name__ == "__main__":
    _module.run_mmseqs_cli()
else:
    sys.modules[__name__] = _module

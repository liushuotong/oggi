"""Compatibility import for oggi.tools.orthofinder."""
import sys
from oggi.tools import orthofinder as _module

if __name__ == "__main__":
    _module.run_orthofinder_cli()
else:
    sys.modules[__name__] = _module

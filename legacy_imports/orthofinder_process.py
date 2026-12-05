"""Compatibility import for oggi.orthology.orthofinder."""
import sys
from oggi.orthology import orthofinder as _module

if __name__ == "__main__":
    _module.run_orthofinder_cli()
else:
    sys.modules[__name__] = _module

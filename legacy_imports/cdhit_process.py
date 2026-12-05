"""Compatibility import for oggi.clustering.cdhit."""
import sys
from oggi.clustering import cdhit as _module

if __name__ == "__main__":
    _module.run_cdhit()
else:
    sys.modules[__name__] = _module

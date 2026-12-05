"""Compatibility import for oggi.matrices.mcl."""
import sys
from oggi.matrices import mcl as _module

sys.modules[__name__] = _module

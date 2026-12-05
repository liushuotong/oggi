"""Compatibility import for oggi.matrices.collinearity."""
import sys
from oggi.matrices import collinearity as _module

sys.modules[__name__] = _module

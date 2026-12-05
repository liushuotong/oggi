"""Compatibility import for oggi.matrices.blastp."""
import sys
from oggi.matrices import blastp as _module

sys.modules[__name__] = _module

"""Compatibility import for oggi.matrices.assembly."""
import sys
from oggi.matrices import assembly as _module

sys.modules[__name__] = _module

"""Compatibility import for oggi.family.identification."""
import sys
from oggi.family import identification as _module

sys.modules[__name__] = _module

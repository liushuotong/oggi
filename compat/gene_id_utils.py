"""Compatibility import for oggi.family.identifiers."""
import sys
from oggi.family import identifiers as _module

sys.modules[__name__] = _module

"""Compatibility import for oggi.synteny.bed."""
import sys
from oggi.synteny import bed as _module

sys.modules[__name__] = _module

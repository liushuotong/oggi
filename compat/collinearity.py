"""Compatibility import for oggi.synteny.blocks."""
import sys
from oggi.synteny import blocks as _module

sys.modules[__name__] = _module

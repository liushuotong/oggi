"""Compatibility import for oggi.synteny.mcscanx."""
import sys
from oggi.synteny import mcscanx as _module

sys.modules[__name__] = _module

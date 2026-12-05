"""Compatibility import for oggi.synteny.pairs."""
import sys
from oggi.synteny import pairs as _module

sys.modules[__name__] = _module

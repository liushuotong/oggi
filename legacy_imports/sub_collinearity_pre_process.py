"""Compatibility import for oggi.synteny.windows."""
import sys
from oggi.synteny import windows as _module

sys.modules[__name__] = _module

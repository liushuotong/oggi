"""Compatibility import for oggi.synteny.wgdi."""
import sys
from oggi.synteny import wgdi as _module

if __name__ == "__main__":
    _module.run_wgdi_cli()
else:
    sys.modules[__name__] = _module

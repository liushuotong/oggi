"""Former import name for oggi.clustering.louvain_worker."""
import sys
from oggi.clustering import louvain_worker as _module

if __name__ == "__main__":
    import runpy
    runpy.run_path(_module.__file__, run_name="__main__")
else:
    sys.modules[__name__] = _module

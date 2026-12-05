"""Assembly manifest and input filename handling."""
import os


def _stem(path):
    return os.path.splitext(os.path.basename(path))[0]


def load_manifest(manifest_path):
    """Read the reduce manifest: one 'assembly<TAB>pep<TAB>bed' per line."""
    rows = []
    with open(manifest_path) as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line or line.startswith("assembly"):
                continue
            f = line.split("\t")
            if len(f) >= 3:
                rows.append({"assembly": f[0], "pep": f[1], "bed": f[2]})
    return rows

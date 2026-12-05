"""Multiple alignment and gene-tree inference. Versions and command arguments follow the installed executable."""

EXTERNAL = {
    "mafft": ('Align family protein sequences; alignment goes to stdout', '--help', 'mafft'),
    "trimal": ('Trim an existing multiple alignment', '-h', None),
    "iqtree": ('Infer a gene tree from an alignment', '-h', 'iqtree-fasttree'),
    "FastTree": ('Infer an approximate gene tree; tree goes to stdout', '-help', 'iqtree-fasttree'),
}

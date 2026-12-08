---
name: family-copy-number
description: Compare family sizes across assemblies.
---

Use a tab-separated count matrix with one row per family, one column per assembly and unique identifiers. Count loci after resolving transcript isoforms. Use NA for unassessed assemblies. Keep the same family definition and assembly order across plots.

For an identify output, build the matrix with `oggi family-counts --members hits/gene_to_assembly.tsv --assessed-manifest assemblies.tsv -o counts.tsv`. Use the manifest of the completed run to include assessed assemblies with zero hits. For a full partition supply `--clusters selected_clusters.tsv`. Without a manifest the matrix contains observed assemblies only.

Inspect the input before drafting a step. Call `oggi figure copy-number --input INPUT -o FIGURE.pdf`. Supply final dimensions with `--width-mm` and `--height-mm`. Use English labels, 6 pt regular text, a white background and editable vectors. Preserve scientific units and report the source file with the figure.

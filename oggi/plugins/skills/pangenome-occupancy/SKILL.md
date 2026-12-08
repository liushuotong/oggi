---
name: pangenome-occupancy
description: Plot the distribution of families by the number of assemblies occupied.
---

Use the family-by-assembly count matrix. The histogram uses families assessed across every assembly. Report the number excluded for missingness. Occupancy reflects the sampled panel.

For an identify output, build the matrix with `oggi family-counts --members hits/gene_to_assembly.tsv --assessed-manifest assemblies.tsv -o counts.tsv`. Use the manifest of the completed run to include assessed assemblies with zero hits. For a full partition supply `--clusters selected_clusters.tsv`. Without a manifest the matrix contains observed assemblies only.

Inspect the input before drafting a step. Call `oggi figure occupancy --input INPUT -o FIGURE.pdf`. Supply final dimensions with `--width-mm` and `--height-mm`. Use English labels, 6 pt regular text, a white background and editable vectors. Preserve scientific units and report the source file with the figure.

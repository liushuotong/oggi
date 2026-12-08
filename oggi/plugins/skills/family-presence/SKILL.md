---
name: family-presence
description: Plot a family presence and absence matrix.
---

Start with the same assessed locus-count matrix. Encode positive counts as present and zero as absent. Keep missing data distinct. An apparent absence in a fragmented assembly needs sequence or synteny support.

For an identify output, build the matrix with `oggi family-counts --members hits/gene_to_assembly.tsv --assessed-manifest assemblies.tsv -o counts.tsv`. Use the manifest of the completed run to include assessed assemblies with zero hits. For a full partition supply `--clusters selected_clusters.tsv`. Without a manifest the matrix contains observed assemblies only.

Inspect the input before drafting a step. Call `oggi figure presence-absence --input INPUT -o FIGURE.pdf`. Supply final dimensions with `--width-mm` and `--height-mm`. Use English labels, 6 pt regular text, a white background and editable vectors. Preserve scientific units and report the source file with the figure.

---
name: pangenome-pan-core
description: Plot expected pan and core gene-family counts as assemblies are added.
---

Use a family-by-assembly matrix of locus counts covering the full panel. Use one row per orthogroup or defined family and one column per assessed assembly. For a complete clustering partition, use `oggi family-counts` to prepare the matrix. Confirm what counts as one family and whether the samples are independent accessions.

Call `oggi figure pan-core --input counts.tsv -o pan-core.pdf`. Use final dimensions in mm. The figure uses editable lines, English axis labels and a white background.

For each sample size the curves give the mean union (pan) and intersection (core) across all equally likely subsets drawn without replacement. Copy numbers above zero count as presence. A measured zero counts as absence. Families with an unassessed assembly are excluded across the entire curve. Report the number of assemblies and the included and excluded family counts from the tool log. At the full panel size, check the union and intersection against the matrix. Interpret the curve within the sampled panel; extrapolation requires a separate model.

---
name: protein-domains
description: Draw domain architecture along protein sequences.
---

Provide a TSV with protein, length, domain, start, end. Use one-based inclusive amino acid coordinates from a single isoform per locus. Keep overlapping calls if supported; report the source and thresholds.

Inspect the input before drafting a step. Call `oggi figure domains --input INPUT -o FIGURE.pdf`. Supply final dimensions with `--width-mm` and `--height-mm`. Use English labels, 6 pt regular text, a white background and editable vectors. Preserve scientific units and report the source file with the figure.

---
name: synteny-dotplot
description: Plot synteny anchors for one chromosome pair.
---

Use anchored homolog pairs and consistent assembly versions. Columns are left_chr, left_pos, right_chr, right_pos in bp. Use a separate plot per chromosome pair. A hit cluster needs block evidence before interpretation as a duplication.

Inspect the input before drafting a step. Call `oggi figure synteny --input INPUT -o FIGURE.pdf`. Supply final dimensions with `--width-mm` and `--height-mm`. Use English labels, 6 pt regular text, a white background and editable vectors. Preserve scientific units and report the source file with the figure.

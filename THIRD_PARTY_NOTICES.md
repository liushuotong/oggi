# Third-party source notices

The original oggi license text is in [LICENSE](LICENSE), which carries the BSD
2-Clause license and the copyright notice for liushuotong.

The offline viewer embeds [igv.js 3.8.10](https://github.com/igvteam/igv.js/releases/tag/v3.8.10).
The [vendored distribution](oggi/plugins/tables_rs/src/local/igv-3.8.10.min.js)
retains its MIT licence and copyright notices in the file header.

This source distribution also includes copied OrthoFinder and ETE code in
`orthofinder_hog/`. Those files are covered by their GNU GPL notices, not by the
oggi BSD license. The adapted OrthoFinder definitions are GPL-3.0-only, and the
byte-preserved ETE files retain their GPL-3.0-or-later notices and original
author attribution. The full GPL version 3 text is retained in
[orthofinder_hog/LICENSE](orthofinder_hog/LICENSE).

The `hog-tree` integration imports and uses this GPL-licensed code. Distribution
of the integrated code must follow the applicable GPL terms; the project should
not be described as an entirely BSD-only or MIT-only distribution.

See [orthofinder_hog/README.md](orthofinder_hog/README.md) and
`orthofinder_hog/PROVENANCE.json` for source paths, hashes, copied definitions,
author attribution, and the changes made to isolate dependencies and collect
HOG output in memory.

The Windows portable bundle includes MCL 14-137 by Stijn van Dongen and its
Cygwin 1.7.30 runtime. The build retrieves the pair from
[BioLayout](https://github.com/BioLayout/BioLayout/tree/1dfc6c5b3976b57b16b8bb76138f3775b77a6231/src/main/resources/Resources/MCL/Win64).
See the [MCL source distribution](https://micans.org/mcl/src/mcl-14-137.tar.gz)
and [Cygwin sources](https://github.com/cygwin/cygwin/tree/cygwin-1_7_30-release).
The portable bundle includes the GPL text in `bin/mcl/COPYING`.

## Desktop application

The desktop build uses [Electron](https://github.com/electron/electron).
The packaged application includes Electron's license and Chromium third-party
license notices.

### Computer Use

The macOS driver in [desktop/electron/native](desktop/electron/native/README.md)
adapts the native Swift components of [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness/tree/9e7a0955611d0ce6ad198b8b750cbb90ee1d120b/packages/computer-use/cua-macos/native)
and the [Cua driver](https://github.com/trycua/cua/tree/1b50c02e2d34734f64d2d22f54eb76cc97b4a663).
Both [DeepSeek's MIT license](desktop/electron/native/LICENSE.deepseek)
and [the Cua driver MIT license](desktop/electron/native/LICENSE.cua-driver)
are distributed with the macOS app.

The browser backend adapts the element, text, input and download implementations
from [Kimi Code](https://github.com/MoonshotAI/kimi-code/tree/52368f07ef1dd2884412680e384b24b0e4941543/apps/desktop/src/main/browser).
The MIT license and copyright notice (2026 Moonshot AI) are included in
[computer-browser.cjs](desktop/electron/services/computer-browser.cjs)
and [computer-dom.cjs](desktop/electron/services/computer-dom.cjs), which are shipped as source.

### Gene Ontology plant slim

`tbtools_rs/src/goslim_plant.tsv` is an unchanged [plant GO slim](https://current.geneontology.org/ontology/subsets/goslim_plant.tsv) from the Gene Ontology Consortium, retrieved 2026-12-26. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See the [GO citation policy](https://geneontology.org/docs/go-citation-policy/).

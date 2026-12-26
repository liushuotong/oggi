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

### Gene Ontology plant slim

`tbtools_rs/src/goslim_plant.tsv` is an unchanged [plant GO slim](https://current.geneontology.org/ontology/subsets/goslim_plant.tsv) from the Gene Ontology Consortium, retrieved 2026-12-26. [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See the [GO citation policy](https://geneontology.org/docs/go-citation-policy/).

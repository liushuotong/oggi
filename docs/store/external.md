# External tools and report readers

21 store entries · 21 commands · [Overview](../tbtools-store-ports.md)

Some commands only read existing results. Rows 16 and 56 have local file modes only. No Java engines are shipped.

Each link identifies a passing test with nonempty native output for the command. Shared commands may use different presets. These checks do not establish TBtools-II parity. Run `oggi COMMAND --help` for required arguments. Dependency versions and licences remain unverified.

| Store entry | Command and preset | Input → output | Dependencies listed | Scope | Example test |
|---|---|---|---|---|---|
| store:16 · P00342 Simple GO GSEA Wrapper | `ranked-sets` | TSV (item, score) + TSV (term, item) → TSV | — | Local only | [test_stats](../../tests/test_rust_reports.py) |
| store:17 · P00620 MACS2 GUI Wrapper CallPeaks | `peak-summary` | narrowPeak / broadPeak / BED6 / MACS2 BEDPE → TSV / ZIP | macs2 | Core or integrated | [test_macs_broad_empty](../../tests/test_rust_formats.py) |
| store:41 · P00066 Coding Potential Predict - CPC2 | `coding-summary` | CPC2 TXT / transcript FASTA (.gz) → TSV / ZIP | CPC2.py | Core or integrated | [test_replay](../../tests/test_rust_cpc.py) |
| store:42 · P00190 fastANI | `ani-matrix` | FastANI TSV / FASTA / ZIP → TSV / ZIP | fastANI | Core or integrated | [test_ani_empty_report](../../tests/test_rust_formats.py) |
| store:50 · P00320 My BLAT GUI Wrapper | `psl-summary` | PSL / FASTA (.gz) + reference FASTA (.gz) → TSV / PSL / ZIP | blat | Core or integrated | [test_direct](../../tests/test_rust_blat.py) |
| store:51 · P00321 Diamond GUI Wrapper | `tabular-hits` | 12-column TSV / protein FASTA → TSV / ZIP | diamond | Core or integrated | [test_diamond_no_hits](../../tests/test_rust_imports.py) |
| store:52 · P00330 Miniprot GUI Wrapper | `paf-summary` | PAF / protein FASTA (.gz) + reference FASTA (.gz) → TSV / PAF / GFF3 | miniprot | Core or integrated | [test_empty_paf](../../tests/test_rust_miniprot.py) |
| store:53 · P00331 mafft GUI Wrapper | `alignment-summary` | FASTA → TSV / FASTA / ZIP | mafft | Core or integrated | [test_mafft_fasta](../../tests/test_rust_formats.py) |
| store:54 · P00339 FastTree GUI Wrapper | `tree-support` | Newick / aligned FASTA → TSV / NWK / ZIP | FastTree | Core or integrated | [test_fasttree_direct](../../tests/test_rust_extra.py) |
| store:56 · P00340 Figtree Pack Plugin | `tree-diagram` | Newick → SVG | — | Local only | [test_figures](../../tests/test_rust_reports.py) |
| store:57 · P00370 OneStepMCScanX-SuperFast | `collinearity-table` | COLLINEARITY / (hits or protein FASTA) + positions → TSV / ZIP | MCScanX diamond | Core or integrated | [test_diamond_empty_blocks](../../tests/test_rust_imports.py) |
| store:58 · P00380 Quick Genome Dot Plot | `genome-dotplot` | TSV (x, y) / ZIP (points.tsv) / (COLLINEARITY / hits / protein FASTA) + positions → SVG / HTML | MCScanX diamond | Core or integrated | [test_dotplot_blocks](../../tests/test_rust_extensions.py) |
| store:60 · P00382 Mummer | `coords-summary` | TSV (show-coords) / FASTA pair → TSV / ZIP | nucmer show-coords | Core or integrated | [test_span_totals_and_direction_per_pair](../../tests/test_rust_direct_outputs.py) |
| store:65 · P00400 CGSuite | `set-similarity` | TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / OGGI membership ZIP / ZIP (manifest.tsv + coords or FASTA files) → TSV / ZIP | nucmer show-coords | Partial | [test_round_trip_and_subset](../../tests/test_rust_count_matrix.py) |
| store:78 · P00570 BWA-MEM2 GUI Wrapper | `bwa-map` | FASTA / FASTQ (.gz) + reference FASTA (.gz) → SAM / ZIP | bwa-mem2 | Core or integrated | [test_bwa_mates](../../tests/test_rust_magic.py) |
| store:79 · P00580 SAMtools GUI Wrapper | `sam-flags` | SAM / BAM → TSV / SAM / BAM / ZIP | samtools | Core or integrated | [test_indexed_package](../../tests/test_rust_formats.py) |
| store:80 · P00590 BCFtools GUI Wrapper | `vcf-summary` | VCF / VCF.GZ / BCF / SAM / BAM → TSV / TXT / VCF / VCF.GZ / BCF / ZIP | bcftools samtools | Core or integrated | [test_bcf_call](../../tests/test_rust_variants.py) |
| store:81 · P00600 Freebayes GUI Wrapper | `freebayes-call` | SAM / BAM + FASTA (.gz) → VCF / ZIP | freebayes samtools bcftools | Core or integrated | [test_direct](../../tests/test_rust_variants.py) |
| store:82 · P00631 Target Genome Region Mapping | `restore-sam` | SAM / FASTQ / FASTA (.gz) + regions TSV (region, chrom, start, end, length) → SAM | hisat2-align-s hisat2-build-s | Core or integrated | [test_legacy](../../tests/test_rust_hisat.py) |
| store:83 · P00632 Target Genome Region Miniprot | `restore-gff` | GFF3 / protein FASTA + reference FASTA (.gz) + TSV (region, chrom, start, end, length) → GFF3 | miniprot | Core or integrated | [test_restore_gff](../../tests/test_rust_imports.py) |
| store:106 · P00491 PPTX to Image PDF | `slides-export` | PPTX → ZIP (slides.pdf, page-*.png) | soffice pdftoppm | Core or integrated | [test_preset_interiors](../../tests/test_rust_transfer.py) |

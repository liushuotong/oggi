# Local Rust tools

63 store entries · 62 commands · [Overview](../tbtools-store-ports.md)

Local file and report operations, including two independent games.

Each link identifies a passing test with nonempty native output for the command. Shared commands may use different presets. These checks do not establish TBtools-II parity. Run `oggi COMMAND --help` for required arguments. Dependency versions and licences remain unverified.

| Store entry | Command and preset | Input → output | Dependencies listed | Scope | Example test |
|---|---|---|---|---|---|
| store:2 · P00010 Plugin Creator | `form-builder` | TSV (flag, label, default[, type, required, options]) + step for workflows / TXT (all or one #row per line) → HTML / ZIP / JSON | — | Core or integrated | [test_bundle_parity](../../tests/test_rust_direct_form.py) |
| store:9 · P00200 GO KEGG Enrichment Shiny | `set-enrichment` | TSV / GAF 2.2 / KEGG LINK / GMT + TXT + TXT → TSV / ZIP | — | Core or integrated | [test_enrichment_gaf](../../tests/test_rust_local.py) |
| store:10 · P00300 Principal Component Analysis | `matrix-pca` | TSV (id + numeric columns) → ZIP (scores, loadings, variance) | — | Core or integrated | [test_numeric](../../tests/test_rust_analysis.py) |
| store:11 · P00314 qPCRsum Shiny | `qpcr-summary` | TSV / CSV / XLSX (long or wide) → TSV / HTML | — | Core or integrated | [test_grouped](../../tests/test_rust_analysis.py) |
| store:12 · P00315 quickQrtPCR | `relative-expression` | TSV (sample, group, metric, delta_ct) / TSV (metric, quantity or log10_quantity, ct) → ZIP (samples.tsv, groups.tsv) / ZIP (curves.tsv, observations.tsv, curves.svg) | — | Core or integrated | [test_exact](../../tests/test_rust_curves.py) |
| store:14 · P00513 RNAdiff | `volcano-plot` | TSV (id, log2FoldChange, padj) → SVG / HTML / ZIP | — | Core or integrated | [test_compare_directions](../../tests/test_rust_reports.py) |
| store:15 · P00610 QTLseqR GUI Wrapper | `delta-view` | TSV (chrom, position, delta) / QTLseqr TSV → SVG / ZIP | — | Core or integrated | [test_repeat_and_order](../../tests/test_rust_delta_simulate.py) |
| store:18 · P00630 Simple Haplotype Caller(RanbowWinOnly) | `ranbow-eval` | ranbow.single.eval / result.sing / ZIP → ZIP | — | Partial | [test_merged_pair](../../tests/test_rust_ranbow_groups.py) |
| store:19 · P00631 trimPolyA | `trim-polya` | FASTA / FASTQ (.gz) → FASTA / FASTQ (.gz) / ZIP | — | Core or integrated | [test_polya_fasta_scoring](../../tests/test_rust_imports.py) |
| store:21 · P00640 Sanger Sequencing Result Check Advanced | `abif-quality` | AB1 / ABI / QUAL (.gz) / ZIP / OGGI quality ZIP → ZIP (TSV + SVG, optional HTML) | — | Partial | [test_bad_flags](../../tests/test_rust_instrument_qc.py) |
| store:23 · P00100 GO Bubble Plot | `go-bubble` | TSV (label, value, count, p) → SVG | — | Core or integrated | [test_bubble_labels_and_endpoint_colors](../../tests/test_rust_plot_scales.py) |
| store:24 · P00110 Batch Bubble Plot | `batch-bubble` | TSV (group, label, value, count, p) → ZIP (SVG + index.tsv) | — | Core or integrated | [test_independent_by_default](../../tests/test_rust_plot_scales.py) |
| store:25 · P00120 Bubble Shiny | `bubble-filter` | TSV (label, value, count, p) / ZIP (bubbles.tsv) → SVG / HTML | — | Core or integrated | [test_fimo_bubble](../../tests/test_rust_formats.py) |
| store:26 · P00130 Barplot Shiny | `barplot` | TSV (label, value) → SVG | — | Core or integrated | [test_signed_bars_share_baseline](../../tests/test_rust_plot_scales.py) |
| store:27 · P00140 Sample Distance | `sample-distance` | TSV (id + numeric columns) → ZIP (distance.tsv, heatmap.svg) | — | Core or integrated | [test_numeric](../../tests/test_rust_analysis.py) |
| store:28 · P00150 CorrPlot | `corrplot` | TSV (id + numeric columns) → ZIP (TSV + SVG) | — | Core or integrated | [test_numeric](../../tests/test_rust_analysis.py) |
| store:29 · P00160 SuperCorrPlot | `super-corrplot` | TSV (id + numeric columns) → ZIP (TSV + SVG + pairs.tsv) | — | Core or integrated | [test_numeric](../../tests/test_rust_analysis.py) |
| store:30 · P00180 Sankey Plot | `sankey-plot` | TSV (source, target, value) → SVG | — | Core or integrated | [test_plots](../../tests/test_rust_analysis.py) |
| store:31 · P00181 ggVennDiagram ShinyApp | `set-overlap` | TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / OGGI membership ZIP → ZIP (TSV + SVG, optional HTML) | — | Core or integrated | [test_round_trip](../../tests/test_rust_count_overlap.py) |
| store:32 · P00311 Rectangular Manhattan Plot Shiny | `manhattan-plot` | TSV (chrom, position, p) → SVG / HTML | — | Core or integrated | [test_plots](../../tests/test_rust_analysis.py) |
| store:33 · P00341 Simple IGV WebApp | `interval-view` | BED3/4 → SVG / HTML | — | Core or integrated | [test_figures](../../tests/test_rust_reports.py) |
| store:34 · P00514 PanCoreDistribution | `pan-core-table` | TSV (id + numeric columns) → TSV / ZIP (repeats > 0) | — | Core or integrated | [test_statistics](../../tests/test_rust_extensions.py) |
| store:36 · P00061 quickGenome | `genome-summary` | FASTA / FASTA.GZ → TSV / ZIP | — | Core or integrated | [test_records](../../tests/test_rust_analysis.py) |
| store:38 · P00063 Fasta_Statistic | `fasta-summary` | FASTA → ZIP (records.tsv, summary.tsv) | — | Core or integrated | [test_records](../../tests/test_rust_analysis.py) |
| store:39 · P00064 splitSuperBigGenome | `split-records` | FASTA + GTF → ZIP (parts.fa, parts.gtf, map.tsv) | — | Core or integrated | [test_split](../../tests/test_rust_analysis.py) |
| store:40 · P00065 Sequence Processor Tool v1.0 | `sequence-clean` | TXT / FASTA → TXT | — | Core or integrated | [test_records](../../tests/test_rust_analysis.py) |
| store:43 · P00210 Multiprocess RevComSeq | `fasta-revcomp` | FASTA → FASTA | — | Core or integrated | [test_gzip_rna](../../tests/test_rust_suite.py) |
| store:44 · P00211 Sort_Sequence_bySxl | `sequence-sort` | FASTA → FASTA | — | Core or integrated | [test_record_conversions](../../tests/test_rust_suite.py) |
| store:45 · P00212 Bed_Extract_Sequence_bySxl | `bed-extract` | FASTA + BED → FASTA | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:46 · P00213 GeneWindowCounter | `gene-windows` | GFF3 + TSV (chrom, length) → TSV | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:47 · P00271 Quick Interval Gene Anno | `interval-annotate` | GFF3 + BED → TSV | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:49 · P00313 Rapid Gene Family Members Initial Identification | `family-members` | InterProScan JSON or XML (.gz) / InterPro or architecture ZIP / TSV (id, entry, type, name) → ZIP (families, members, proteins, optional genes and matrices) | — | Partial | [test_pending_failure_reasons](../../tests/test_rust_interpro_resume.py) |
| store:55 · P00341 Root a PhyloTree | `tree-root` | Newick → Newick | — | Core or integrated | [test_distances](../../tests/test_rust_extra.py) |
| store:59 · P00381 RepeatMaskandStatistics | `repeat-mask` | FASTA + BED → ZIP (masked.fa, summary.tsv) | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:61 · P00383 GenomeSyn_tool | `block-ribbons` | TSV (start1, end1, start2, end2) / COORDS (optional layout TSV) → SVG / HTML | — | Core or integrated | [test_layout_inferred](../../tests/test_rust_reports.py) |
| store:62 · P00384 GeneCorrectionStatistics | `annotation-diff` | GFF3 + GFF3 → ZIP (changes.tsv, summary.tsv) | — | Core or integrated | [test_change_report](../../tests/test_rust_analysis.py) |
| store:63 · P00390 Fastq to Fasta | `fastq-to-fasta` | FASTQ → FASTA | — | Core or integrated | [test_record_conversions](../../tests/test_rust_suite.py) |
| store:64 · P00391 Fasta Sort By Length | `fasta-sort-length` | FASTA → FASTA | — | Core or integrated | [test_record_conversions](../../tests/test_rust_suite.py) |
| store:66 · P00401 WGDI_Prepare | `wgdi-export` | GFF3 + TSV (chrom, length) → ZIP (genes.gff, genome.lens) | — | Core or integrated | [test_wgdi](../../tests/test_rust_analysis.py) |
| store:67 · P00402 WGDI_Genome_Compare | `lens-compare` | ancestor TSV or lens / wgdi-export ZIP × 2 or reference + alignment CSV or blockinfo CSV or ksfit CSV / fit summary TSV / ZIP → TSV / ZIP | — | Partial | [test_mixture_figure](../../tests/test_rust_wgdi_fit.py) |
| store:69 · P00481 Batch Protein Paramters Calc | `protein-summary` | FASTA → TSV | — | Core or integrated | [test_records](../../tests/test_rust_analysis.py) |
| store:70 · P00511 Centro Locate | `plant-landmarks --sliding` | Plant FASTA / FASTA.GZ → ZIP (overview, candidates, optional ends and sliding window evidence) | — | Core or integrated | [test_settings](../../tests/test_rust_landmark_windows.py) |
| store:71 · P00512 T2Tvalidator | `plant-landmarks --sliding --ends` | Plant FASTA / FASTA.GZ → ZIP (overview, candidates, optional ends and sliding window evidence) | — | Core or integrated | [test_settings](../../tests/test_rust_landmark_windows.py) |
| store:75 · P00551 Plant TF Binding Motif Shift | `motif-crosswalk` | TSV (source, target) + MEME (.gz) → ZIP | — | Partial | [test_outputs](../../tests/test_rust_report_audit.py) |
| store:76 · P00552 Fimo Binding Site Scan | `fimo-summary` | FIMO TSV / TSV.GZ / ZIP → TSV / ZIP | — | File handling only | [test_outputs](../../tests/test_rust_report_audit.py) |
| store:77 · P00560 Genome VarScan | `paf-differences` | PAF / PAF.GZ (cs:Z) → TSV / ZIP | — | Partial | [test_tags](../../tests/test_rust_paf_source.py) |
| store:84 · P00640 HiMT_Toolkit | `gfa-view` | GFA1 / GFA2 / FASTA / FAI (optional gzip) [+ reference and PAF] → ZIP | — | Partial | [test_random_removal](../../tests/test_rust_gfa_topology.py) |
| store:85 · P00220 Batch Sub | `batch-sub` | UTF-8 text and a from/to TSV → New text or match counts | — | Core or integrated | [test_sub_preview_and_replace](../../tests/test_rust_tables.py) |
| store:86 · P00230 BEDtools Intersect GUI Simple Wrapper Only Win | `bed-intersect` | BED + BED → TSV | — | Core or integrated | [test_tables](../../tests/test_rust_local.py) |
| store:87 · P00240 Obtain Correlation and P-value Matrix Base On Expression Matrix Win | `correlation-matrix` | TSV (id + numeric columns) → ZIP (correlation.tsv, pvalues.tsv) | — | Core or integrated | [test_numeric](../../tests/test_rust_analysis.py) |
| store:88 · P00250 Prepare Input Files for Cytoscape Based on Correlation and P-value Matrix | `cytoscape-export` | TSV (r) + TSV (p) → ZIP (nodes.tsv + edges.tsv) | — | Core or integrated | [test_network](../../tests/test_rust_suite.py) |
| store:89 · P00260 Obain Taxon ID as Order Shown in Newick Tree | `newick-tips` | Newick → TSV (order, label) | — | Core or integrated | [test_duplicates_and_escaped_newick](../../tests/test_rust_suite.py) |
| store:90 · P00270 Obtain genes in candidate interval | `interval-genes` | GFF3 + BED → TSV | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:91 · P00280 Conserved Domain Sequences Extraction for Phylogenetic Tree | `domain-extract` | Protein FASTA + interpro-table TSV / matches.tsv / ZIP → FASTA / ZIP | — | Core or integrated | [test_domain_copies](../../tests/test_rust_formats.py) |
| store:92 · P00450 Excel to Tab | `excel-to-tab` | XLSX with optional sheet name → UTF-8 TSV | — | Core or integrated | [test_excel](../../tests/test_rust_tables.py) |
| store:93 · P00451 File Join ShinyApp | `table-join` | Two TSVs and a shared column with unique right-hand keys → TSV retaining all left-hand rows | — | Core or integrated | [test_join_parity](../../tests/test_rust_tables.py) |
| store:99 · P00410 The BEST Gift | `valley-post` | TXT (title + note) → HTML | — | Independent game | [test_valley_course](../../tests/test_rust_extra.py) |
| store:100 · P00420 Random Item Select Advanced | `random-select` | UTF-8 TXT → UTF-8 TXT | — | Core or integrated | [test_sample](../../tests/test_rust_suite.py) |
| store:101 · P00430 Random Random Item Rolling Select | `rolling-draw` | TXT (one item per line) → HTML | — | Core or integrated | [test_safe_pages](../../tests/test_rust_local.py) |
| store:105 · P00490 Simple Screen Draw | `draw-overlay` | PNG / JPEG → HTML | — | Core or integrated | [test_safe_pages](../../tests/test_rust_local.py) |
| store:107 · P00500 Quick Make a QRcode | `qr-code` | UTF-8 TXT → PNG / SVG | — | Core or integrated | [test_qr](../../tests/test_rust_suite.py) |
| store:108 · P00510 Mine Sweep Game | `tile-survey` | TXT (title or ID/URL + optional label) → HTML | — | Independent game | [test_tile_title_escaping_and_seeded_permutation](../../tests/test_rust_direct_outputs.py) |
| store:110 · P00521 Paper PDF Word Frequency | `pdf-words` | PDF / ZIP → TSV (word, count) | — | Core or integrated | [test_batch_pdf](../../tests/test_rust_analysis.py) |

# TBtools-II native migration inventory

[Tracking issue #2](https://github.com/liushuotong/oggi/issues/2) · 2026-12-23 store snapshot (UTC+8).
The 119 active entries include 12 out-of-scope Pro entries. The 107 remaining
entries plus four existing bridge operations and three oggi add-ons give 114
migration targets. Store line numbers disambiguate repeated IDs, including P00640.
Commented entries, binaries, contacts and download URLs are omitted.

The seven `oggi:` rows have [native commands](../GUIDE.md#native-tbtools-reports).
For those rows, **blocked** tracks outstanding compatibility work.
The 107 store entries are an [inventory](https://github.com/liushuotong/oggi/pull/3).
Their routes and I/O are
proposed file contracts based on independent prototypes, not statements about
installed commands or verified TBtools behavior. A dash means no known dependency
or linked PR. “Unverified” means the contract, version or licence still requires
review. R and CLI routes may accept an existing report without executing an engine.
The legacy Java routes in [GUIDE](../GUIDE.md) are not native implementations.

Update each row with its PR, versions, licence and shared-fixture comparison before
marking it done. Keep blocked entries visible and record the outstanding evidence.
Run `python -m unittest discover -s tests -p test_tbtools_inventory.py` after edits.

| Key | ID and name | Category | Proposed route | Input | Output | Dependencies | Licence | Status | Evidence or blocker | PR |
|---|---|---|---|---|---|---|---|---|---|---|
| store:2 | P00010-Plugin Creator | Basic | Standalone Rust | TSV (flag, label, default[, type, required, options]) + step for workflows / TXT (all or one #row per line) | HTML / ZIP / JSON | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:4 | P00030-Rserver | Basic | R / local reports | TXT (one package per line) | TSV / ZIP | Rscript Seurat-R | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:6 | P00080-Single Cell Sequencing Seurat Shiny | Data Analyses | R / local reports | TSV (id + numeric columns) | TSV / ZIP | Seurat-R | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:7 | P00090-WGCNA Shiny | Data Analyses | R / local reports | TSV (id + numeric columns) | TSV / ZIP | Rscript | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:8 | P00170-Batch DEGs Analysis Tools | Data Analyses | R / local reports | TSV (id + samples) + TSV (sample, group) | ZIP (two-group or batch reports) | Rscript | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:9 | P00200-GO KEGG Enrichment Shiny | Data Analyses | Standalone Rust | TSV / GAF 2.2 / KEGG LINK / GMT + TXT + TXT | TSV / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:10 | P00300-Principal Component Analysis | Data Analyses | Standalone Rust | TSV (id + numeric columns) | ZIP (scores, loadings, variance) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:11 | P00314-qPCRsum Shiny | Data Analyses | Standalone Rust | TSV / CSV / XLSX (long or wide) | TSV / HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:12 | P00315-quickQrtPCR | Data Analyses | Standalone Rust | TSV (sample, group, metric, delta_ct) / TSV (metric, quantity or log10_quantity, ct) | ZIP (samples.tsv, groups.tsv) / ZIP (curves.tsv, observations.tsv, curves.svg) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:13 | P00350-Differential Gene Expression Analysis-DESeq2 Wrapper | Data Analyses | R / local reports | TSV (id + samples) + TSV (sample, group) | ZIP (two-group or batch reports) | Rscript | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:14 | P00513-RNAdiff | Data Analyses | Standalone Rust | TSV (id, log2FoldChange, padj) | SVG / HTML / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:15 | P00610-QTLseqR GUI Wrapper | Data Analyses | Standalone Rust | TSV (chrom, position, delta) / QTLseqr TSV | SVG / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:16 | P00342-Simple GO GSEA Wrapper | Data Analyses | CLI wrapper / local reports | TSV (item, score) + TSV (term, item) | TSV / ZIP | GSEA | Unverified | blocked | Optional upstream engine may require Java. Native file mode only | — |
| store:17 | P00620-MACS2 GUI Wrapper CallPeaks | Data Analyses | CLI wrapper / local reports | narrowPeak / broadPeak / BED6 / MACS2 BEDPE | TSV / ZIP | macs2 | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:18 | P00630-Simple Haplotype Caller(RanbowWinOnly) | Data Analyses | Standalone Rust | ranbow.single.eval / result.sing / ZIP | ZIP | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:19 | P00631-trimPolyA | Data Analyses | Standalone Rust | FASTA / FASTQ (.gz) | FASTA / FASTQ (.gz) / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:20 | P00639-Crispr Stitch | Data Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:21 | P00640-Sanger Sequencing Result Check Advanced | Data Analyses | Standalone Rust | AB1 / ABI / QUAL (.gz) / ZIP / oggi quality ZIP | ZIP (TSV + SVG, optional HTML) | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:22 | P00641-SuperDecode | Data Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:23 | P00100-GO Bubble Plot | Data Visualization | Standalone Rust | TSV (label, value, count, p) | SVG | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:24 | P00110-Batch Bubble Plot | Data Visualization | Standalone Rust | TSV (group, label, value, count, p) | ZIP (SVG + index.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:25 | P00120-Bubble Shiny | Data Visualization | Standalone Rust | TSV (label, value, count, p) / ZIP (bubbles.tsv) | SVG / HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:26 | P00130-Barplot Shiny | Data Visualization | Standalone Rust | TSV (label, value) | SVG | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:27 | P00140-Sample Distance | Data Visualization | Standalone Rust | TSV (id + numeric columns) | ZIP (distance.tsv, heatmap.svg) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:28 | P00150-CorrPlot | Data Visualization | Standalone Rust | TSV (id + numeric columns) | ZIP (TSV + SVG) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:29 | P00160-SuperCorrPlot | Data Visualization | Standalone Rust | TSV (id + numeric columns) | ZIP (TSV + SVG + pairs.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:30 | P00180-Sankey Plot | Data Visualization | Standalone Rust | TSV (source, target, value) | SVG | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:31 | P00181-ggVennDiagram ShinyApp | Data Visualization | Standalone Rust | TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / oggi membership ZIP | ZIP (TSV + SVG, optional HTML) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:32 | P00311-Rectangular Manhattan Plot Shiny | Data Visualization | Standalone Rust | TSV (chrom, position, p) | SVG / HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:33 | P00341-Simple IGV WebApp | Data Visualization | Standalone Rust | BED3/4 | SVG / HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:34 | P00514-PanCoreDistribution | Data Visualization | Standalone Rust | TSV (id + numeric columns) | TSV / ZIP (repeats > 0) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:35 | P00060-Batch SMART | Sequence Analyses | network / local reports | InterProScan TSV, JSON or XML (.gz) / oggi annotation ZIP / UniProt IDs (TXT) | TSV / ZIP | curl | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:36 | P00061-quickGenome | Sequence Analyses | Standalone Rust | FASTA / FASTA.GZ | TSV / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:37 | P00062-CutSignalP | Sequence Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:38 | P00063-Fasta_Statistic | Sequence Analyses | Standalone Rust | FASTA | ZIP (records.tsv, summary.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:39 | P00064-splitSuperBigGenome | Sequence Analyses | Standalone Rust | FASTA + GTF | ZIP (parts.fa, parts.gtf, map.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:40 | P00065-Sequence Processor Tool v1.0 | Sequence Analyses | Standalone Rust | TXT / FASTA | TXT | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:41 | P00066-Coding Potential Predict - CPC2 | Sequence Analyses | CLI wrapper / local reports | CPC2 TXT / transcript FASTA (.gz) | TSV / ZIP | CPC2.py | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:42 | P00190-fastANI | Sequence Analyses | CLI wrapper / local reports | FastANI TSV / FASTA / ZIP | TSV / ZIP | fastANI | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:43 | P00210-Multiprocess RevComSeq | Sequence Analyses | Standalone Rust | FASTA | FASTA | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:44 | P00211-Sort_Sequence_bySxl | Sequence Analyses | Standalone Rust | FASTA | FASTA | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:45 | P00212-Bed_Extract_Sequence_bySxl | Sequence Analyses | Standalone Rust | FASTA + BED | FASTA | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:46 | P00213-GeneWindowCounter | Sequence Analyses | Standalone Rust | GFF3 + TSV (chrom, length) | TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:47 | P00271-Quick Interval Gene Anno | Sequence Analyses | Standalone Rust | GFF3 + BED | TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:48 | P00290-Batch Protein Anno in InterPro | Sequence Analyses | network / local reports | InterProScan TSV, JSON or XML (.gz) / oggi annotation ZIP / UniProt IDs (TXT) | TSV / ZIP | curl | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:49 | P00313-Rapid Gene Family Members Initial Identification | Sequence Analyses | Standalone Rust | InterProScan JSON or XML (.gz) / InterPro or architecture ZIP / TSV (id, entry, type, name) | ZIP (families, members, proteins, optional genes and matrices) | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:50 | P00320-My BLAT GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | PSL / FASTA (.gz) + reference FASTA (.gz) | TSV / PSL / ZIP | blat | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:51 | P00321-Diamond GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | 12-column TSV / protein FASTA | TSV / ZIP | diamond | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:52 | P00330-Miniprot GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | PAF / protein FASTA (.gz) + reference FASTA (.gz) | TSV / PAF / GFF3 | miniprot | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:53 | P00331-mafft GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | FASTA | TSV / FASTA / ZIP | mafft | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:54 | P00339-FastTree GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | Newick / aligned FASTA | TSV / NWK / ZIP | FastTree | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:55 | P00341-Root a PhyloTree | Data Analyses | Standalone Rust | Newick | Newick | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:56 | P00340-Figtree Pack Plugin | Sequence Analyses | CLI wrapper / local reports | Newick | SVG / PDF / PNG / JPEG | FigTree | Unverified | blocked | Optional upstream engine may require Java. Native file mode only | — |
| store:57 | P00370-OneStepMCScanX-SuperFast | Sequence Analyses | CLI wrapper / local reports | COLLINEARITY / (hits or protein FASTA) + positions | TSV / ZIP | MCScanX diamond | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:58 | P00380-Quick Genome Dot Plot | Sequence Analyses | CLI wrapper / local reports | TSV (x, y) / ZIP (points.tsv) / (COLLINEARITY / hits / protein FASTA) + positions | SVG / HTML | MCScanX diamond | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:59 | P00381-RepeatMaskandStatistics | Sequence Analyses | Standalone Rust | FASTA + BED | ZIP (masked.fa, summary.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:60 | P00382-Mummer | Sequence Analyses | CLI wrapper / local reports | TSV (show-coords) / FASTA pair | TSV / ZIP | nucmer show-coords | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:61 | P00383-GenomeSyn_tool | Sequence Analyses | Standalone Rust | TSV (start1, end1, start2, end2) / COORDS (optional layout TSV) | SVG / HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:62 | P00384-GeneCorrectionStatistics | Sequence Analyses | Standalone Rust | GFF3 + GFF3 | ZIP (changes.tsv, summary.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:63 | P00390-Fastq to Fasta | Sequence Analyses | Standalone Rust | FASTQ | FASTA | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:64 | P00391-Fasta Sort By Length | Sequence Analyses | Standalone Rust | FASTA | FASTA | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:65 | P00400-CGSuite | Sequence Analyses | CLI wrapper / local reports | TSV (set, item) / TSV (item or Orthogroup, groups..., optional Total) / oggi membership ZIP / ZIP (manifest.tsv + coords or FASTA files) | TSV / ZIP | nucmer show-coords | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:66 | P00401-WGDI_Prepare | Data Analyses | Standalone Rust | GFF3 + TSV (chrom, length) | ZIP (genes.gff, genome.lens) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:67 | P00402-WGDI_Genome_Compare | Data Analyses | Standalone Rust | ancestor TSV or lens / wgdi-export ZIP × 2 or reference + alignment CSV or blockinfo CSV or ksfit CSV / fit summary TSV / ZIP | TSV / ZIP | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:68 | P00480-Quick Protein Anno | Sequence Analyses | network / local reports | TXT + TSV (id, annotation) / UniProt IDs / protein FASTA | TSV / ZIP | curl diamond | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:69 | P00481-Batch Protein Paramters Calc | Sequence Analyses | Standalone Rust | FASTA | TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:70 | P00511-Centro Locate | Sequence Analyses | Standalone Rust | Plant FASTA / FASTA.GZ | ZIP (overview, candidates, optional ends and sliding window evidence) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:71 | P00512-T2Tvalidator | Sequence Analyses | Standalone Rust | Plant FASTA / FASTA.GZ | ZIP (overview, candidates, optional ends and sliding window evidence) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:72 | P00530-Batch qPCR Primer Design | Sequence Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:73 | P00540-Batch Target Region Primer Design | Sequence Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:74 | P00550-Primer Check | Sequence Analyses | Unverified | Unverified | Unverified | Unverified | Unverified | blocked | No native implementation | — |
| store:75 | P00551-Plant TF Binding Motif Shift | Sequence Analyses | Standalone Rust | TSV (source, target) + MEME (.gz) | ZIP | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:76 | P00552-Fimo Binding Site Scan | Sequence Analyses | Standalone Rust | FIMO TSV / TSV.GZ / ZIP | TSV / ZIP | — | Unverified | blocked | Existing output only | — |
| store:77 | P00560-Genome VarScan | Sequence Analyses | Standalone Rust | PAF / PAF.GZ (cs:Z) | TSV / ZIP | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:78 | P00570-BWA-MEM2 GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | FASTA / FASTQ (.gz) + reference FASTA (.gz) | SAM / ZIP | bwa-mem2 | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:79 | P00580-SAMtools GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | SAM / BAM | TSV / SAM / BAM / ZIP | samtools | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:80 | P00590-BCFtools GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | VCF / VCF.GZ / BCF / SAM / BAM | TSV / TXT / VCF / VCF.GZ / BCF / ZIP | bcftools samtools | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:81 | P00600-Freebayes GUI Wrapper | Sequence Analyses | CLI wrapper / local reports | SAM / BAM + FASTA (.gz) | VCF / ZIP | freebayes samtools bcftools | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:82 | P00631-Target Genome Region Mapping | Sequence Analyses | CLI wrapper / local reports | SAM / FASTQ / FASTA (.gz) + regions TSV (region, chrom, start, end, length) | SAM | hisat2-align-s hisat2-build-s | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:83 | P00632-Target Genome Region Miniprot | Sequence Analyses | CLI wrapper / local reports | GFF3 / protein FASTA + reference FASTA (.gz) + TSV (region, chrom, start, end, length) | GFF3 | miniprot | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:84 | P00640-HiMT_Toolkit | Sequence Analyses | Standalone Rust | GFA1 / GFA2 / FASTA / FAI (optional gzip) [+ reference and PAF] | ZIP | — | Unverified | blocked | Partial prototype, original workflow unverified | — |
| store:85 | P00220-Batch Sub | Text or Table Manipulation | Standalone Rust | UTF-8 text and a from/to TSV | New text or match counts | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:86 | P00230-BEDtools Intersect GUI Simple Wrapper Only Win | Text or Table Manipulation | Standalone Rust | BED + BED | TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:87 | P00240-Obtain Correlation and P-value Matrix Base On Expression Matrix Win | Text or Table Manipulation | Standalone Rust | TSV (id + numeric columns) | ZIP (correlation.tsv, pvalues.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:88 | P00250-Prepare Input Files for Cytoscape Based on Correlation and P-value Matrix | Text or Table Manipulation | Standalone Rust | TSV (r) + TSV (p) | ZIP (nodes.tsv + edges.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:89 | P00260-Obain Taxon ID as Order Shown in Newick Tree | Text or Table Manipulation | Standalone Rust | Newick | TSV (order, label) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:90 | P00270-Obtain genes in candidate interval | Text or Table Manipulation | Standalone Rust | GFF3 + BED | TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:91 | P00280-Conserved Domain Sequences Extraction for Phylogenetic Tree | Text or Table Manipulation | Standalone Rust | Protein FASTA + interpro-table TSV / matches.tsv / ZIP | FASTA / ZIP | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:92 | P00450-Excel to Tab | Text or Table Manipulation | Standalone Rust | XLSX with optional sheet name | UTF-8 TSV | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:93 | P00451-File Join ShinyApp | Text or Table Manipulation | Standalone Rust | Two TSVs and a shared column with unique right-hand keys | TSV retaining all left-hand rows | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:94 | P00512-Get Intron GXF | Text or Table Manipulation | network / local reports | GFF3 / GTF | GFF3 / GTF | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:95 | P00040-Web Awesome | Misc | network / local reports | TSV (title, url) | HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:96 | P00070-Pubmed Summary | Misc | network / local reports | CSV (PMID, Title, Journal, Publication Year) | ZIP (articles.tsv, years.tsv, journals.tsv) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:97 | P00312-Aspera for HTS Data TurboDL | Misc | network / local reports | TXT (accessions or paths) / ENA TSV (fastq, sra, submitted, public) | ZIP (manifest.tsv and optional files) | ascp curl | Unverified | blocked | FASP sessions still fail intermittently | — |
| store:98 | P00360-Aspera Wrapper | Misc | network / local reports | TXT (accessions or paths) / ENA TSV (fastq, sra, submitted, public) | ZIP (manifest.tsv and optional files) | ascp curl | Unverified | blocked | FASP sessions still fail intermittently | — |
| store:99 | P00410-The BEST Gift | Misc | Standalone Rust | TXT (title + note) | HTML | — | Unverified | blocked | No independent parity implementation | — |
| store:100 | P00420-Random Item Select Advanced | Misc | Standalone Rust | UTF-8 TXT | UTF-8 TXT | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:101 | P00430-Random Random Item Rolling Select | Misc | Standalone Rust | TXT (one item per line) | HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:102 | P00440-Youtube Download | Misc | network / local reports | TXT (one URL) | ZIP (manifest.tsv, optional video) | yt-dlp ffmpeg ffprobe | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:103 | P00460-Simple Dict | Misc | network / local reports | TSV (term, definition) | HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:104 | P00470-Simple Random Music | Misc | network / local reports | TXT (title or ID/URL + optional label) | HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:105 | P00490-Simple Screen Draw | Misc | Standalone Rust | PNG / JPEG | HTML | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:106 | P00491-PPTX to Image PDF | Misc | CLI wrapper / local reports | PPTX | ZIP (slides.pdf, page-*.png) | soffice pdftoppm | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:107 | P00500-Quick Make a QRcode | Misc | Standalone Rust | UTF-8 TXT | PNG / SVG | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:108 | P00510-Mine Sweep Game | Misc | Standalone Rust | TXT (title or ID/URL + optional label) | HTML | — | Unverified | blocked | No independent parity implementation | — |
| store:109 | P00520-Batch Paper Fetch | Misc | network / local reports | TXT (arXiv / PLOS ONE) | ZIP (manifest.tsv, optional PDF) | curl | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| store:110 | P00521-Paper PDF Word Frequency | Misc | Standalone Rust | PDF / ZIP | TSV (word, count) | — | Unverified | blocked | No shared TBtools-II reference fixture verified | — |
| oggi:table-transpose | TableTools.transpose | Bridge | Standalone Rust | TSV | TSV | — | BSD-2-Clause | blocked | 2.550 matches the rectangular fixture but accepts ragged rows | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:table-melt | TableTools.melt | Bridge | Standalone Rust | Wide TSV | TSV (ID, variable, value) | — | BSD-2-Clause | blocked | 2.550 omits the header and accepts duplicate column keys | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:table-cast | TableTools.castLongToWide | Bridge | Standalone Rust | Three-column TSV, optional --no-header | TSV | — | BSD-2-Clause | blocked | 2.550 handles duplicate cells and missing values differently | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:matrix-heatmap | tbtools-heatmap | Bridge | Standalone Rust | TSV | SVG, PNG or PDF | OS fonts for PNG/PDF | BSD-2-Clause | blocked | Independent renderer, awaiting a versioned RPC comparison | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:plant-go-slim | Plant GO Slim | Add-on | Standalone Rust | ID and annotations (TSV) | TSV | — | BSD-2-Clause / GO data CC BY 4.0 | done | ReportCore 29833ec, 3 matching outputs and 1 matching rejection | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:kegg-ko-counts | KEGG KO Counts | Add-on | Standalone Rust | ID and annotations (TSV) | TSV | — | BSD-2-Clause | done | ReportCore 29833ec, 3 matching outputs and 1 matching rejection | [#4](https://github.com/liushuotong/oggi/pull/4) |
| oggi:busco-review | BUSCO Review | Add-on | Standalone Rust | BUSCO full_table.tsv | TSV | — | BSD-2-Clause | done | ReportCore 29833ec, 3 matching outputs and 1 matching rejection | [#4](https://github.com/liushuotong/oggi/pull/4) |

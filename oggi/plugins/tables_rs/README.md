# OGGI table tools

Build from the repository root with `cargo build --release --locked --manifest-path oggi/plugins/tables_rs/Cargo.toml`.
For a non-default target directory, set `OGGI_TABLES_BIN` to the absolute path of the resulting executable.
The local macOS build includes this executable. A Python wheel includes the crate sources and lockfile.
For a wheel installation, build from the installed manifest or put the compiled executable on PATH.

Use the Python CLI to publish new files. Its temporary file is committed only on success.
The Rust process writes data on stdout and diagnostics on stderr. No shell is involved.

- `oggi excel-to-tab --input book.xlsx --sheet Orders -o orders.tsv` exports a sheet's cell values. The first sheet is the default. Formulas require saved nonempty values. Number formatting is not reproduced. Dates are emitted in ISO format. The sheet must fit in memory.
- `oggi table-join --input orders.tsv --right prices.tsv --key SKU --backend rust -o joined.tsv` keeps left rows in order and requires unique right keys. The right table is indexed in memory. Python remains the default for strict TSV parsing. With auto, Python is used only when the Rust executable is unavailable.
- `oggi batch-sub --input joined.tsv --rules rules.tsv --preview -o counts.tsv` counts selected matches. Omit `--preview` and choose a new output to apply the substitutions. Rules have a two-column TSV header of `from` and `to`. Matching is literal and case sensitive. The earliest position wins, ties follow rule order and inserted text is never rescanned. Empty replacements delete matches. The tool treats the source as raw UTF-8 text and preserves line endings. Do not use raw replacement to edit field boundaries in structured files.

Test with `python -m unittest discover -s tests -p test_rust_tables.py -v` after installing the project and openpyxl. The Excel fixtures use openpyxl only for tests.

## Additional native utilities

The utilities in `oggi.plugins.rust_suite.TOOLS` use the same build, publication rule,
Agent plan and bilingual desktop catalog. Use `oggi COMMAND --help` for columns, flags and defaults.
Gzip support depends on the input reader. All output paths must be new.

Examples from the original batch follow.

| Commands | Contract |
|---|---|
| go-bubble, batch-bubble | TSV with label, value, count and p. Batch also needs group and produces a ZIP with index.tsv and one SVG per group. Column names are configurable. |
| barplot | TSV with label and value. Signed horizontal bars in input order. |
| fasta-revcomp, sequence-sort, fasta-sort-length | FASTA records in memory. Stable sorting by length, GC fraction or identifier. GC denominator excludes ambiguous bases and gaps. |
| fastq-to-fasta | Streams records, preserves titles and rejects inconsistent quality lengths. |
| cytoscape-export | Two symmetric TSV matrices keyed by the same identifiers. ZIP with nodes.tsv and edges.tsv. |
| newick-tips | One semicolon-terminated Newick tree. |
| random-select | One nonblank item per line. Optional seed, deduplication and replacement. |
| qr-code | UTF-8 payload, output extension .png or .svg. |

Use `python -m unittest discover -s tests -p 'test_rust_*.py' -v`.
Install openpyxl, Pillow and zxing-cpp to include the Excel and independent QR checks.
The Rust suite does not load TBtools binaries. Original GUI and script behavior may differ.

## Local protein tables and dot plots

The tabular-hits command summarizes existing 12-column tables by default.
With --diamond it compares a local protein FASTA to itself or a second FASTA
specified with --reference. The ZIP includes hits.tsv, summary.tsv and diamond.log.
The summary includes zero-hit queries. The first word of each header must be unique.
One terminal stop marker is removed. Inputs and ZIP members are held in memory.

For collinearity-table, supplying --positions enables MCScanX on an existing hit
table. For genome-dotplot, select --mcscanx to use a hit table with positions.
On either command, --diamond with positions accepts one combined protein FASTA
and runs both programs. The positions file must cover every protein ID.
BED4 is the default. Use --id-second for chromosome, ID, start and end with
1-based inclusive coordinates. The block ZIP preserves the original matches,
including self hits, which are excluded from the MCScanX input.
With no blocks the ZIP omits the plot and the standalone plotting command fails.

The executables diamond and MCScanX are external dependencies. The launcher checks
PATH and the diamond-runtime/bin and mcscanx-runtime/bin directories under
~/.local/share/oggi. Tests in test_rust_imports cover simulated output and failures.

## Extracting annotated domains

The domain-extract command accepts an unaligned protein FASTA and --matches
pointing to an interpro-table TSV, matches.tsv or its original ZIP. The --domain
accession must match signature (entry for matches.tsv), or interpro with
--by interpro. Identifiers are the first FASTA header tokens. Coordinates are
one-based, inclusive. A single terminal stop marker is ignored. Location and
fragment columns must appear together. Within a location, numbered fragments
are concatenated by increasing coordinate, excluding the intervening residues.

Identical spans are deduplicated. The default --copies all adds __copyN to
multiple copies. Longest selects the longest total span, resolving ties by
coordinate order. Strict rejects multiple locations. Output ID collisions fail.
Use --report with a ZIP target to retain the sequence file and a selection audit.
This command reads existing annotations and requires no external backend.

## Local alignment and variant files

For sam-flags or vcf-summary, indexed mode sorts the input into a private job
directory and packages the BAM or BCF with its CSI index. Counts come from
the index and are checked against a full decode. The optional --region accepts
a single reference:start-end, one-based and inclusive. A selection can overlap
the interval even if its first position is outside it. Empty matches retain headers.

The sam-flags markdup mode runs name sorting, fixmate, coordinate sorting and
duplicate marking before indexing. It resets existing duplicate annotations and
retains all records. The metrics JSON omits the backend command path.
The vcf-summary filter mode selects existing records by FILTER and optional
minimum QUAL. The default retains PASS only. A quality threshold excludes
missing QUAL. These modes require local SAMtools or BCFtools, tested with 1.25.

## Assembly comparisons

coords-summary accepts --other for two local FASTA assemblies. set-similarity
accepts --assemblies for a ZIP containing 2 to 40 FASTA files at the root.
Group names come from the file stems. Both modes require MUMmer 4 nucmer
and show-coords on PATH or in ~/.local/share/oggi/mummer-runtime/bin.
Pairs are processed sequentially with one thread by default. The report
includes all segments in the denominator even when no alignments are reported.
Input is limited to 8 GiB of uncompressed FASTA, 64 MiB per line, 64 MiB of
coordinate tables and 200,000 blocks. Inspect index.html after extracting the ZIP.

Use set-similarity --comparisons on the result ZIP to replay it offline.
Legacy manifests without assembly-lengths.tsv retain the original denominator
based on segments present in the coordinate reports.

## Maintaining the integration

The Python registry in oggi.plugins.rust_suite.TOOLS defines CLI arguments, bilingual desktop
parameter metadata and Agent arguments. The three table commands live in rust_tables.py.
Register file fields and output types in the workflow contract before adding a new command.
Use explicit opt-in flags for transfers or model execution. A local manifest, a parsed report
and a backend run have different meanings. The status report counts registry matches per
store row, including aliases. It does not certify original-plugin compatibility.

Use the locked release build for both CLI and app validation. From the repository root run

    cargo fmt --check --manifest-path oggi/plugins/tables_rs/Cargo.toml
    cargo clippy --locked --release --manifest-path oggi/plugins/tables_rs/Cargo.toml -- -D warnings
    cargo build --locked --release --manifest-path oggi/plugins/tables_rs/Cargo.toml
    PYTHONPATH=tests:. python -B -m unittest discover -s tests -p 'test_rust_*.py' -v

Check for skipped tests if the binary or optional comparison packages are missing.
The tests use temporary workspaces and simulated external programs where indicated.
Bundle nested Rust modules, HTML and JavaScript assets with the source distribution.

### HiMT graph viewer

Run `oggi gfa-view --input example.gfa --output graph.zip` and open the
extracted index.html offline. GFA1 S and L records define the graph. P, W,
C and J records are counted but omitted. A self-loop adds two to the degree.
Components ignore orientation and sum known segment lengths without subtracting
overlaps. An empty length means unknown. Input can be gzip compressed, with
limits of 128 MiB decompressed, 5,000 segments and 10,000 links. The report
contains identifiers, orientations and overlaps but omits sequence strings.
This implements visualization only, without running HiMT or an assembler.

### Ranbow evaluation collector

Run `oggi ranbow-eval --input shards.zip --output report.zip` on existing
results. The ZIP layout is [eval/]processor/ranbow.single.eval with canonical
nonnegative decimal processor IDs. Collect in bytewise filename order, matching
the upstream collector under LC_ALL=C. Single evaluation files and result.sing
also work, optionally gzipped. Keep one format per archive. Current candidate
rows, older arrow-marked blocks and two-column counts are supported. Only
candidate rows permit verifying scores and first-best ties. The report retains
original identifiers in result.sing. It does not call or assemble haplotypes.
Limits are 64 MiB decoded, 4096 ZIP entries and one million selected records.

### Existing PAF differences

Use `oggi paf-differences --input example.paf -o differences.tsv` to decode
short or long minimap2 cs tags. Add --report and use a ZIP output for an
offline browser and per-alignment counts. Inputs can be gzip compressed.
Coordinates are half-open on the forward strand of each axis. Insertions
consume no target span. Deletions and skips consume no query span. All rows
are kept independently, including secondary and overlapping alignments.
This reports observed differences only. No mapper or variant caller runs.
Limits are 100,000 alignments, 500,000 events and approximately 96 MiB of
event rows. No base strings appear in the report.

### Restore reference coordinates

Use restore-sam or restore-gff with --input, --regions and --output. The
tab-separated map has region, chrom, start, end and length columns. Each
region is a forward slice [start,end) of a reference of the given full
length. Only forward slices are supported. Alignment strands may be either
orientation. No reference or aligner is required. The SAM output is marked
unsorted. When mates come from different slices, inferred template length
is reset to zero and the proper-pair bit is cleared. SA entries are lifted,
while unsupported position-bearing tags such as XA or OA cause an error.
GFF3 output includes updated Miniprot ##PAF target coordinates. Feature
phase and attributes are preserved. No embedded FASTA or ID merging.

### BWA-MEM2 local mapping

The bwa-map command checks reads and validates SAM output.
It requires bwa-mem2 on PATH or under ~/.local/share/oggi/bwa-runtime/bin.
Supply --input, --reference and optionally --mate, --format fasta or fastq,
--threads and --report. A temporary index is built for each run. BWA-MEM2
aligns the reads. The wrapper verifies the index files, reference dictionary,
primary read identities, alignment spans and end flags before publishing
a SAM file or a ZIP with alignments.sam and summary.tsv. Canonical read
names are staged with a disposable /1 or /2 suffix to accommodate the
backend's automatic name trimming. No prebuilt index or TBtools is required.

### Local UCSC BLAT

By default, psl-summary reads nucleotide PSL with a standard version 3 header
or no header and writes TSV. Providing --reference switches the input to query
FASTA. Both FASTA files may be gzipped. The adapter normalizes sequences to
uppercase and uses the first word of each header as a unique name. It runs
standalone BLAT with nucleotide defaults, validates strand-aware block bounds,
sequence lengths, counts and gaps, then writes headerless PSL. With --report,
the ZIP contains hits.psl and summary.tsv, including queries with no hits.
The staged input limit is 8 GiB combined. ZIP mode accepts up to 256 MiB of PSL.

Install blat separately on PATH or under ~/.local/share/oggi/blat-runtime/bin.
See [UCSC distribution terms](https://hgdownload.soe.ucsc.edu/admin/exe/macOSX.arm64/blat/)
before use. OGGI does not redistribute BLAT.

### Local Miniprot

Without --reference, paf-summary summarizes existing PAF and restore-gff
restores coordinates from existing GFF3. With --reference, both take a protein
FASTA as --input and call a local miniprot executable (PATH or
~/.local/share/oggi/miniprot-runtime/bin). Standard FASTA and gzip are supported.
paf-summary emits PAF or, with --gff, GFF3 containing PAF comments.
restore-gff extracts forward slices from the full reference using --regions
(region, chrom, start, end, length in a tab-separated file, zero-based,
end-exclusive), maps once across all slices and returns chromosome-level GFF3.
Overlapping intervals are separate targets. The wrapper preserves unmapped
PAF rows. Target coverage summaries skip such rows. A full reference can
require additional temporary disk space for normalized bases and slices.

### Standard-curve statistics

relative-expression defaults to relative mode with a required reference group.
For an existing table of measurements, --mode curve expects metric, quantity
and ct. Use --mode log-curve with metric, log10_quantity and ct if quantities
are already on a base-10 log scale. Omit --reference in both curve modes.
Each observation has equal weight. Each metric must have at least three
distinct levels and a finite negative fitted slope. The ZIP includes per-metric
OLS statistics, fitted observations with residuals and an SVG chart.
Curve results are not applied to relative-mode calculations.

### Local VCF workflows

freebayes-call and vcf-summary --mode call accept a local SAM or BAM and a
reference FASTA (optionally gzip). Both build scratch indices, sort the
alignment and check its sequence dictionary. FreeBayes uses default settings.
BCFtools uses mpileup and multiallelic variant-only calling with diploid
defaults. Both outputs are checked against the reference with BCFtools.
freebayes-call --report includes the VCF, counts by contig and validation
diagnostics. Counts distinguish record totals from individual alternatives.
vcf-summary --mode normalize uses bcftools norm to check REF, left-align
and split multiallelic records. These modes require local SAMtools and
BCFtools, plus freebayes for freebayes-call. No executable is redistributed.

### Regional HISAT2 mapping (restore-sam)

Adding --reference full.fa activates read mapping. Supply --input reads.fastq.gz,
--regions regions.tsv and --output restored.sam. Optional --mate supplies the
second end, --format fasta selects FASTA, and --threads accepts 1 through 64.
Rust stages forward slices, checks the HISAT2 small index, validates alignment
records and shifts SAM positions back to the full reference. Install both
hisat2-build-s and hisat2-align-s on PATH or in ~/.local/share/oggi/hisat2-runtime/bin.
Omit --reference to restore an existing SAM without HISAT2. Mapping against
selected slices can change mapping quality and omit alignments crossing edges.

### Plant TF annotation crosswalk

Use oggi motif-crosswalk --input pairs.tsv --catalog catalog.meme --output links.zip.
Supply confirmed source and target ID columns. The source matches the alternate
identifier in a MOTIF header by default, or the primary ID with --key motif.
The input is a minimal text MEME catalog with letter-probability matrices.
All matched blocks are copied once, unchanged, in library order. The ZIP
keeps the annotations, unmatched pairs and unused entries separate. With no
matches it omits selected.meme. No homology or binding activity is inferred.

### CPC2 transcript reports

Use coding-summary with --input cpc2.txt -o summary.tsv to summarize an
eight- or nine-column CPC2 table. With --predict the input is a transcript
FASTA (optionally gzip) and the output is a ZIP containing classifications.tsv
and summary.tsv. Optional --reverse and --orf-start forward the corresponding
CPC2 switches. The Python 3 CPC2.py executable must be on PATH or installed
under ~/.local/share/oggi/cpc2-runtime/bin. The upstream program passes its
own paths through a shell, so install it under a simple absolute Unix path.
IDs must be unique first tokens. U is read as T. Supported bases are ACGTUN.
The transcript names are restored only after checking backend IDs and lengths.

### Batch ABIF quality checks

Pass a ZIP of .ab1 or .abi files to abif-quality to create an offline index,
per-file reports, samples.tsv and a position-weighted summary.tsv. Use
--quality-cutoff 20 to define qualifying positions, --hide-names to omit
member names, and --traces for the optional four-channel viewer. Extract
the complete output before opening index.html. Ranges are one-based and
inclusive. Equal longest runs resolve to the first one. No qualifying
positions produce length zero and blank endpoints. A batch accepts up to
512 traces, 32 MiB per member and 256 MiB total uncompressed input. The
uncompressed per-file reports together are also limited to 256 MiB.
Filename masking does not anonymize trace data. Single-file output is unchanged.

### WGDI ranked dot plots

lens-compare accepts two lens files or two wgdi-export ZIPs. To rank an
existing 12-column hit table, add --hits hits.tsv and choose ZIP output.
For each plain lens file provide --gff-a or --gff-b respectively (WGDI
columns, not GFF3). Positions use gene order or --position end. Score is
inclusive and E-value exclusive. After filtering, keep the first occurrence
of each pair, rank by descending bit score with ties in file order and apply
--repeat-number per query. --multiple sets the red ranks. Five more ranks
are blue, then gray. --blast-reverse swaps the first two hit columns.
The result contains lengths.tsv, audit.tsv, points.tsv and ranked.svg.
genome-dotplot can also read the result ZIP using normalized x and y.

### GFA route review

Use `gfa-view --input graph.gfa.gz --paths -o graph.zip` to include paths.html, paths.tsv, steps.tsv and jumps.tsv. Extract the ZIP before browsing. P and W records are checked against oriented L and J records in either traversal direction. Comparisons use literal overlap strings and numeric jump distances. W requires 0M. No sequence inference. Limits are 20,000 extra records and 100,000 total steps. Without this flag the original graph report ignores P, W and J.

### Shared reference coverage

For set-similarity with --comparisons or --assemblies, use --shared-reference GROUP to partition one reference into maximal half-open intervals by the exact set of groups covering each position. A missing pair is excluded. A recorded pair with zero hits remains selectable. In shared-intervals.tsv, group_mask is a decimal integer with bit positions from shared-groups.tsv (least significant bit first). shared-depth.tsv includes depth zero. Extract the ZIP and open shared.html to filter groups and export merged intervals meeting a threshold. This reports coordinate overlap only. The reference name is case sensitive.

### Per-position smoothing

delta-view --mode smooth accepts a TSV with CHROM, POS, deltaSNP and optionally G. Use --counts for AD_REF.LOW, AD_REF.HIGH, AD_ALT.LOW, AD_ALT.HIGH instead of deltaSNP and G. Each group must have a positive total. The difference is HIGH minus LOW using the sum of the two counts per group. The local constant fit evaluates the tricube kernel at each distinct position separately per chromosome. The default radius in smooth mode is 2000000 bp. In qtlseq mode specify --window-bp explicitly and provide the chosen CI column. This does not simulate bounds or estimate significance. Evaluation at every input point can differ from interpolated locfit defaults.

Add --interpolate for the one-dimensional locfit-style grid with cut 0.8. The output includes pointwise_delta and, when present, pointwise_G for comparison. neighbors and weight_sum always describe direct neighborhoods. Sparse grids without positive support are rejected. Inputs are capped at 200000 rows, 500 groups and 100 million total neighborhood contributions.

### G-prime inference

delta-view --mode estimate accepts the smoothing inputs with G and deltaSNP or the four --counts columns. After per-chromosome smoothing, fit one log-normal background across all groups. --outlier-filter deltaSNP retains raw absolute differences below --filter-threshold (default 0.1). Hampel uses the lower median absolute deviations on the log scale. Both use a half-sample mode and compute upper-tail probabilities directly, followed by a global Benjamini-Hochberg correction. Nonpositive fitted median or mode, zero log variance and insufficient backgrounds are errors. See model.tsv for the fit and inference.tsv for all rows, including excluded observations. The latter is accepted by --mode gprime for replay.

### QTLseq simulated bounds

delta-view --mode simulate --bulk-sizes 35,40 accepts CHROM, POS, deltaSNP, DP.LOW and DP.HIGH. With --counts, use the four count columns instead of deltaSNP. Without DP columns in that mode the depth is the smaller of the two group totals. Set --population F2 or RIL, --interval (percent), --replications, --min-index and --seed. The default radius for simulation is 1000000 bp. The ordered sizes are HIGH,LOW. A single size applies to both. For each distinct floored smoothed minimum depth a deterministic stream samples the lower quantile. bounds.tsv records signed estimates and absolute cutoffs, simulation.tsv records parameters, and replay.tsv can be used with --mode qtlseq and the same --interval. Different seeds or software versions can yield different estimates.

# Network, transfer and offline tools

12 store entries · 10 commands · [Overview](../tbtools-store-ports.md)

Local modes and test doubles do not verify live providers. Rows 97 and 98 share one transfer command. Row 104 plays user-selected local files only.

Each link identifies a passing test with nonempty native output for the command. Shared commands may use different presets. These checks do not establish TBtools-II parity. Run `oggi COMMAND --help` for required arguments. Dependency versions and licences remain unverified.

| Store entry | Command and preset | Input → output | Dependencies listed | Scope | Example test |
|---|---|---|---|---|---|
| store:35 · P00060 Batch SMART | `interpro-table --architecture --evidence smart` | InterProScan TSV, JSON or XML (.gz) / OGGI annotation ZIP / UniProt IDs (TXT) → TSV / ZIP | curl | Partial | [test_two_missing_sources](../../tests/test_rust_interpro_resume.py) |
| store:48 · P00290 Batch Protein Anno in InterPro | `interpro-table --architecture --evidence ipr` | InterProScan TSV, JSON or XML (.gz) / OGGI annotation ZIP / UniProt IDs (TXT) → TSV / ZIP | curl | Partial | [test_two_missing_sources](../../tests/test_rust_interpro_resume.py) |
| store:68 · P00480 Quick Protein Anno | `annotation-lookup` | TXT + TSV (id, annotation) / UniProt IDs / protein FASTA → TSV / ZIP | curl diamond | Core or integrated | [test_ambiguous_and_empty](../../tests/test_rust_quick_annotation.py) |
| store:94 · P00512 Get Intron GXF | `intron-gxf` | GFF3 / GTF → GFF3 / GTF | — | Core or integrated | [test_intervals](../../tests/test_rust_analysis.py) |
| store:95 · P00040 Web Awesome | `web-directory` | TSV (title, url) → HTML | — | Core or integrated | [test_bookmark_defaults](../../tests/test_rust_local.py) |
| store:96 · P00070 Pubmed Summary | `pubmed-summary` | CSV (PMID, Title, Journal, Publication Year) → ZIP (articles.tsv, years.tsv, journals.tsv) | — | Core or integrated | [test_reports](../../tests/test_rust_local.py) |
| store:97 · P00312 Aspera for HTS Data TurboDL | `ena-transfer --protocol aspera --file-group fastq` | TXT (accessions or paths) / ENA TSV (fastq, sra, submitted, public) → ZIP (manifest.tsv and optional files) | ascp curl | Transfer stability unverified | [test_resume_evidence](../../tests/test_rust_ena_resume.py) |
| store:98 · P00360 Aspera Wrapper | `ena-transfer --protocol aspera` | TXT (accessions or paths) / ENA TSV (fastq, sra, submitted, public) → ZIP (manifest.tsv and optional files) | ascp curl | Transfer stability unverified | [test_resume_evidence](../../tests/test_rust_ena_resume.py) |
| store:102 · P00440 Youtube Download | `video-fetch` | TXT (one URL) → ZIP (manifest.tsv, optional video) | yt-dlp ffmpeg ffprobe | Core or integrated | [test_video_links](../../tests/test_rust_transfer.py) |
| store:103 · P00460 Simple Dict | `local-dictionary` | TSV (term, definition) → HTML | — | Core or integrated | [test_online_modes](../../tests/test_rust_local.py) |
| store:104 · P00470 Simple Random Music | `random-player` | TXT (title) → HTML | — | Local only | [test_music_local_offline](../../tests/test_rust_local.py) |
| store:109 · P00520 Batch Paper Fetch | `paper-fetch` | TXT (arXiv / PLOS ONE) → ZIP (manifest.tsv, optional PDF) | curl | Core or integrated | [test_external_contract](../../tests/test_rust_transfer.py) |

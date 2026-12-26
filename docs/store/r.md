# R tools and local reports

5 store entries · 4 commands · [Overview](../tbtools-store-ports.md)

The R modes require a separate local runtime and packages. Local reports do not reproduce interactive Shiny applications.

Each link identifies a passing test with nonempty native output for the command. Shared commands may use different presets. These checks do not establish TBtools-II parity. Run `oggi COMMAND --help` for required arguments. Dependency versions and licences remain unverified.

| Store entry | Command and preset | Input → output | Dependencies listed | Scope | Example test |
|---|---|---|---|---|---|
| store:4 · P00030 Rserver | `r-packages` | TXT (one package per line) → TSV / ZIP | Rscript Seurat-R | Core or integrated | [test_roundtrip](../../tests/test_rust_managed_libraries.py) |
| store:6 · P00080 Single Cell Sequencing Seurat Shiny | `cell-counts` | TSV (id + numeric columns) → TSV / ZIP | Seurat-R | Core or integrated | [test_stats](../../tests/test_rust_reports.py) |
| store:7 · P00090 WGCNA Shiny | `weighted-adjacency` | TSV (id + numeric columns) → TSV / ZIP | Rscript | Core or integrated | [test_auto_power_chosen](../../tests/test_rust_reports.py) |
| store:8 · P00170 Batch DEGs Analysis Tools | `count-contrast --batch both --r-profile auto` | TSV (id + samples) + TSV (sample, group) → ZIP (two-group or batch reports) | Rscript | Core or integrated | [test_batch_model_contract](../../tests/test_rust_extra.py) |
| store:13 · P00350 Differential Gene Expression Analysis-DESeq2 Wrapper | `count-contrast --deseq2 --r-profile auto` | TSV (id + samples) + TSV (sample, group) → ZIP (two-group or batch reports) | Rscript | Core or integrated | [test_batch_model_contract](../../tests/test_rust_extra.py) |

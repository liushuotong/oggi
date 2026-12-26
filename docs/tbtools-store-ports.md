# TBtools store tools for OGGI (preview)

[Issue #2](https://github.com/liushuotong/oggi/issues/2) tracks 114 targets.
The [inventory](https://github.com/liushuotong/oggi/pull/3) pins the 2026-12-23
snapshot. The [seven bridge and add-on tools](https://github.com/liushuotong/oggi/pull/4)
were merged in PR #4. This preview covers the other 107 non-Pro store rows.
The implementations use separate executables, `oggi-tables` here and
`oggi-tbtools` in the seven-tool change. The legacy bridge remains available.

| Review batch | Store rows | Distinct commands | What to check |
|---|---:|---:|---|
| 1. [Local Rust tools](store/native.md) | 63 | 62 | File contracts, plots, reports, local utilities |
| 2. [External tools and report readers](store/external.md) | 21 | 21 | Optional engines, existing results, local-only modes |
| 3. [Network, transfer and offline tools](store/network.md) | 12 | 10 | Explicit download options, caching, verification and recovery |
| 4. [R tools and local reports](store/r.md) | 5 | 4 | Package checks and optional R execution |
| **Routed** | **101** | **97** | **No TBtools-II parity sign-off** |

The four batches group original workflows. They do not predict the process launched by every
mode. For example, rows 16 and 56 only compute local scores and draw SVG trees. The actual
implementation labels are 65 native, 19 CLI/report, 12 network/report and 5 R/report.
The network group includes offline modes. Row 104 only plays user-selected local files.
The two independent games do not reproduce the originals.

Rows 8/13, 35/48, 70/71 and 97/98 share commands with different presets.
Use the store row to disambiguate repeated ID P00640 (21 and 84).
`plugin-status` and `contrast-summary` are supporting commands outside the 97.
Six entries have no command in this preview. They remain blocked in the manifest.

| Row | Store name |
|---|---|
| 20 | Crispr Stitch |
| 22 | SuperDecode |
| 37 | CutSignalP |
| 72 | Batch qPCR Primer Design |
| 73 | Batch Target Region Primer Design |
| 74 | Primer Check |

## From a source checkout

Use an isolated Python environment. For the slide rendering tests on Ubuntu,
install `fonts-noto-cjk`. The macOS renderer uses STHeiti and Windows uses
Microsoft YaHei. Run the following from the repository root.

```sh
python -m pip install -e '.[figures]' 'pytest>=8' openpyxl Pillow zxing-cpp
cargo build --locked --release --manifest-path tbtools_rs/Cargo.toml
cargo build --locked --release --manifest-path oggi/plugins/tables_rs/Cargo.toml
oggi tbtools-map --manifest '#35'
oggi tbtools-map --manifest P00640
oggi tbtools-map '#35' --form smart.json
oggi tbtools-map -o store.tsv
oggi excel-to-tab --help
```

For a local example in a new empty directory, run

```sh
printf 'id\tvalue\na\t1\nb\t2\n' > left.tsv
printf 'id\tlabel\na\tA\n' > right.tsv
oggi table-join --input left.tsv --right right.tsv --key id --backend rust -o joined.tsv
```

The result keeps both left rows and adds the label A to the first. The second
label is empty. A repeated output path fails. The existing `table-join` keeps
strict Python parsing by default. Use `--backend rust` to require Rust or
`--backend auto` to prefer it. The Rust TSV reader skips empty lines and can
accept unterminated quoted fields.
See [usage and file formats](../oggi/plugins/tables_rs/README.md) for further examples.

Use the command name from the linked tables in the desktop catalog or agent.
The JSON manifest describes parameters and preset flags. A row lookup does not
launch the command or supply input paths. Dedicated graphical panels for every
plugin are outside this preview. The CLI, planner and desktop share catalog metadata.

## Evidence and limits

The manifest separates local coverage from upstream acceptance. A working command
can still have `status: blocked` while the reference version, shared fixture or
licence review is missing. No common TBtools-II version was used for the comparison.
An existing report, an offline test double and a real engine run give different
evidence. Minimum supported third-party versions are unverified. No credentials,
external engines, TBtools archives or Pro implementations are bundled.
For ENA transfers, configure a local client and `OGGI_ENA_AUTH` outside workflows.
Tests of retry and resume logic do not certify live FASP throughput or reliability.

The following commands exercise the store suite and regenerate the four tables.
Run them from a source checkout with the release binary built above.

```sh
cargo test --locked --release --manifest-path oggi/plugins/tables_rs/Cargo.toml
PYTHONPATH=.:tests:legacy_imports python -B tests/trace_rust_execution.py "$PWD" /tmp/oggi-store-trace.json
python -B tests/store_review.py /tmp/oggi-store-trace.json
```

The trace records successful native invocations with nonempty output in passing
tests. It stores command and test names, without arguments or file contents.
The table generator requires such evidence for every routed command. A shared
command test does not establish every preset or backend combination.
Full CI also builds the subcoli library and runs the strict repository suite.
Release packaging paths are wired for macOS, Linux and Windows. A published
prebuilt release and clean-install checks on all platforms remain outstanding.

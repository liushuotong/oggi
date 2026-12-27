<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/oggi/oggi.svg">
    <img src="assets/oggi/light/oggi-light.svg" width="88" alt="oggi">
  </picture>
</p>
<h1 align="center">oggi</h1>
<p align="center"><strong>Compare gene families across plant genomes and pangenomes</strong></p>
<p align="center">
  <a href="#install">Install</a> ·
  <a href="#first-analysis">Try an example</a> ·
  <a href="GUIDE.md#quick-start">Run a full workflow</a> ·
  <a href="GUIDE.md">User guide</a> ·
  <a href="#citation">Citation</a>
</p>

When a gene family appears smaller in one assembly, how do you tell gene loss from a gap in the annotation?

**oggi** helps you identify family members, compare the order of neighboring genes and place candidate copies on gene trees. Design a workflow on the desktop or run the same analysis commands from a terminal.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/workbench-dark.png">
  <img src="assets/screenshots/workbench-light.png" width="100%" alt="The oggi workflow editor showing assembly checks, representative transcripts, functional annotation and BUSCO completeness before review">
</picture>

## Choose a starting point

| What you have | What you can do | Where to start |
| --- | --- | --- |
| Genome FASTA and GFF3 files | Select representative transcripts and prepare matched protein and coordinate files. | [`reduce`](GUIDE.md#reduce) |
| A family HMM and reference proteins | Identify candidate members and trace each locus back to its assembly. | [`identify`](GUIDE.md#identify) |
| Family members and genomic coordinates | Test for conserved gene order around each locus and inspect anchor pairs. | [`subcoli`](GUIDE.md#local-synteny-and-the-rust-backend) |
| Proteomes or existing BUSCO results | Infer marker gene trees and summarize them into a species tree with ASTRAL-IV. | [`busco` and `species-tree`](GUIDE.md#busco-and-species-tree-construction) |
| Family proteins, trees or orthogroup assignments | Compare candidate partitions, infer hierarchical orthogroups or reuse OrthoFinder results. | [`cluster`](GUIDE.md#clustering-methods) · [HOGs](GUIDE.md#family-hog-inference) · [OrthoFinder](GUIDE.md#whole-proteome-orthofinder-and-hog-import) |

For an end-to-end analysis, follow the [plant gene family workflow](GUIDE.md#quick-start). The [evaluation guide](GUIDE.md#evaluation-and-metric-reports) explains how to read the comparison reports and inspect the selected partition.

## Install

The screenshots and examples describe **3.3.0 on `main`**. The [published packages](https://github.com/liushuotong/oggi/releases) may be from an earlier version.

For the desktop, see [macOS](#macos-desktop) or [Windows and Linux](#windows-and-linux-desktops).

### Command line and terminal agent

On Linux, WSL2 or Apple Silicon macOS, start with Git, Conda and a C compiler. On macOS, install the Xcode Command Line Tools first.

```sh
git clone https://github.com/liushuotong/oggi.git
cd oggi
conda env create -f environment.yml
conda activate oggi
python -m pip install --no-deps -e .
oggi --version
```

This installs the CLI and terminal agent. The [installation guide](GUIDE.md#installation) lists dependencies by task and explains how to enable optional GPU tools.

## First analysis

**Distinguish a zero count from missing data.** Run this example in an empty directory with the `oggi` environment active. It uses three synthetic loci and requires no genome downloads or model connection.

```sh
printf 'gene_1\tA\ngene_2\tA\ngene_3\tB\n' > members.tsv
printf 'assembly\nA\nB\nC\n' > assessed.tsv
printf 'assembly\nA\nB\nC\nD\n' > panel.tsv

oggi family-counts --members members.tsv --label Example \
  --assessed-manifest assessed.tsv --panel-manifest panel.tsv \
  -o counts.tsv
cat counts.tsv
```

| Family | A | B | C | D |
| --- | ---: | ---: | ---: | ---: |
| Example | 2 | 1 | 0 | NA |

Assembly A has two assigned loci and B has one. C was assessed and had no hits (`0`). D was included for display but never assessed (`NA`). In a real analysis, check assembly completeness, annotation quality and local synteny before interpreting a zero as gene loss.

To use your own results, replace `members.tsv` with the headerless `gene_to_assembly.tsv` from `oggi identify`. Use the assembly manifest from that analysis for `--assessed-manifest`.

## Desktop and research workflows

Open **Workflow → Library** to customize a family, phylogeny or combined workflow. Dock the file browser, terminal and results beside the canvas, or move a panel into its own window.

| [Tools and command previews](docs/tbtools-store-ports.md) | [Research and review](GUIDE.md#research-in-project-chat) |
| --- | --- |
| ![Preview the matrix heatmap command using counts.tsv](assets/screenshots/tool-preview.png) | ![Configure skills and checks for individual research steps](assets/screenshots/research-flow.png) |
| In **Settings → Tools & extensions**, search by task, command or plugin ID. Check the inputs and preview the command before adding it to a plan or workflow. | In **Research → Flow & skills**, assign skills and output checks to individual steps. Review the draft before launch and follow progress in the activity timeline. |

### Native tools

The **TBtools** filter shows 108 entries mapped to 104 commands. Some entries share a command with different presets. The desktop uses Rust executables without a Java host. Some modes also need R, external programs or network access. Check the [coverage and compatibility notes](docs/tbtools-plugins.md) for each tool.

For a source installation, build the two executables from the repository root. The desktop build handles this step on macOS.

```sh
cargo build --release --locked --manifest-path tbtools_rs/Cargo.toml
cargo build --release --locked --manifest-path oggi/plugins/tables_rs/Cargo.toml
```

From the example directory, run `oggi matrix-heatmap --input counts.tsv -o counts.svg`. The [resulting heatmap](assets/screenshots/counts.svg) shows missing values in gray.

### macOS desktop

On macOS 14 or later, install Node.js and npm, activate the Conda environment above and run these commands in the repository root.

```sh
OGGI_PYTHON="$(command -v python)" ./desktop/macos/build.sh
open "$HOME/Applications/oggi.app"
```

### Windows and Linux desktops

See the [Windows setup instructions](packaging/windows/README.md) and [Linux package instructions](packaging/linux/Install.txt). Desktop packages include their own Python runtime. After installing the desktop, run `oggi gui` from an analysis directory to open that workspace.

### Terminal

Run `oggi agents` in a trusted analysis directory. New workspaces default to
[automatic execution](oggi/agents/README.md#automatic-execution) with the current user's shell privileges.
Use `/plan` to draft a workflow,
`/check` to inspect inputs and `/run` to execute the reviewed steps.

The [agent guide](oggi/agents/README.md) covers model access, conversation history and run records. The [research guide](GUIDE.md#research-in-project-chat) describes which project materials can reach a configured model.

## Citation

[Methodological pitfalls in plant pangenome gene family identification may lead to biased evolutionary inferences](https://doi.org/10.64898/2026.05.15.725319)

[Troubleshooting](GUIDE.md#troubleshooting-and-migration) · [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

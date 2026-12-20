<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/oggi/oggi.svg">
    <img src="assets/oggi/light/oggi-light.svg" width="100" alt="oggi">
  </picture>
</p>
<h1 align="center">oggi</h1>
<p align="center">Plant gene families, synteny and phylogeny across genomes</p>
<p align="center">
  <a href="#install">Install</a> ·
  <a href="GUIDE.md#quick-start">First analysis</a> ·
  <a href="GUIDE.md">User guide</a> ·
  <a href="oggi/agents/README.md">Agents</a>
</p>

**3.3.0** adds a native macOS app alongside the terminal and command line.
Identify family members, inspect conserved gene order and infer orthogroups
from gene and species trees.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/home-dark.png">
  <img src="assets/screenshots/home.png" width="100%" alt="The oggi desktop with a local workspace and three analysis shortcuts">
</picture>

| [Analysis tools](GUIDE.md#command-overview) | [Newick preview](GUIDE.md#macos-desktop) |
| --- | --- |
| ![Browse tools by biological task](assets/screenshots/tools.png) | ![Inspect an illustrative tree of 13 grasses](assets/screenshots/phylogeny.png) |

## Install

Start in the repository root on macOS or Linux with Conda and a C compiler.

```sh
conda env create -f environment.yml
conda activate oggi
python -m pip install --no-deps -e .
oggi --version
```

### macOS desktop

On macOS 14 or later, install the Xcode Command Line Tools, then build and open the app.

```sh
OGGI_PYTHON="$(command -v python)" ./desktop/macos/build.sh
open "$HOME/Applications/oggi.app"
```

### Terminal

Run `oggi agents` in an analysis directory. Use `/plan` to draft a workflow,
`/check` to inspect inputs and `/run` to execute the reviewed steps.

[Windows setup](packaging/windows/README.md) · [Workflow examples](GUIDE.md#quick-start) · [Troubleshooting](GUIDE.md#troubleshooting-and-migration)

## Citation

[Methodological pitfalls in plant pangenome gene family identification may lead to biased evolutionary inferences](https://doi.org/10.64898/2026.05.15.725319)

[License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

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
  <a href="oggi/agents/README.md">Agents</a> ·
  <a href="docs/tbtools-store-ports.md">Native store tools (preview)</a>
</p>

**3.3.0** runs on macOS, Windows and Linux with desktop, terminal and command-line interfaces.
Identify family members, inspect conserved gene order and infer orthogroups
from gene and species trees.

<img src="assets/screenshots/home-dark.png" width="100%" alt="oggi desktop in a clean local workspace">

| [Workflow designer](GUIDE.md#macos-desktop) | [Settings](GUIDE.md#macos-desktop) |
| --- | --- |
| ![Review the plant workflow](assets/screenshots/desktop-workflow.png) | ![Adjust appearance and language](assets/screenshots/desktop-settings.png) |

## Install

Start in the repository root on macOS or Linux with Conda and a C compiler.

```sh
conda env create -f environment.yml
conda activate oggi
python -m pip install --no-deps -e .
oggi --version
```

Conda and pip install the CLI and terminal agent. Install the desktop application separately.

The seven [native TBtools reports](GUIDE.md#native-tbtools-reports) require the
`oggi-tbtools` executable. See the [plugin inventory](docs/tbtools-plugins.md)
for compatibility with the legacy Java and RPC integrations.

### Windows and Linux desktops

Open the installed desktop or run `oggi gui` from a workspace. The
[Windows installer](packaging/windows/README.md) and [Linux packages](packaging/linux/Install.txt)
include their own Python runtime. Linux requires X11 or XWayland.

### macOS desktop

Use Python 3.11, Node.js, npm and Cargo on macOS 14 or later. The React desktop shares its Electron interface with Windows and Linux.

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

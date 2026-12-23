# oggi for Windows x64

Run **oggi-3.3.0-windows-x64-setup.exe** to install for the current user.
Launch **oggi** from the Start menu. The installation includes Python, Electron
and the terminal. No WSL or administrator account is required.
The default folder is `%LOCALAPPDATA%\Programs\oggi`. Run `oggi.exe` there
for the terminal, or `oggi-desktop.exe` for the GUI. To replace an earlier
installer build, remove the old application in Windows Settings first.

## Conda and portable CLI

With the local channel available, run

```powershell
conda create -n oggi -c ./dist/conda --override-channels oggi=3.3.0
conda activate oggi
oggi agents
```

For the portable installation, extract the entire ZIP into a folder. Double-click **oggi.exe** to open the
terminal agent. To work in your data folder, launch the executable from
PowerShell, for example:

```powershell
& "C:\Tools\oggi\oggi.exe" --version
& "C:\Tools\oggi\oggi.exe" agents --workspace "D:\Plant data"
```

For a family workflow, use this command inside the TUI:

```text
/workflow family --fast --gff-dir gff --genome-dir genomes --hmm family.hmm --ref refs.faa -o results
/check
/run
```

The ZIP contains Windows executables for the Rust preprocessor, terminal,
local synteny library and DIAMOND, plus embedded CPython and the Python
dependencies. Use double quotes around Windows paths containing spaces.
Family identification uses an installed hmmsearch or the included PyHMMER.
Native CLI commands also work directly, e.g. `oggi.exe reduce --fast`.
With two or more proteomes, `oggi.exe orthofinder -i proteomes -o groups`
uses DIAMOND reciprocal best hits if OrthoFinder is absent. See
`groups/Orthogroups/OG.long.tsv` for candidate protein groups (singletons included)
and `groups/windows_rbh.json` for the method and counts. HOGs require an existing
OrthoFinder run (`--results-dir DIR`) or upstream inference.

For family clustering, `oggi.exe cluster -i family.fa --gene-map genes.tsv -M similarity-mcl -o clusters`
uses DIAMOND when MMseqs2 is absent and the bundled MCL 14-137 executable when
MCL is absent from PATH. Its Cygwin DLL is included. Installed command-line tools take precedence. Check the
run manifest for the commands used.
For natural-language use, configure the model endpoint as described in the
[project README](../../GUIDE.md#terminal-agent).

[DIAMOND v2.2.9 source](https://github.com/bbuchfink/diamond/tree/v2.2.9) ·
[OrthoFinder installation](https://orthofinder.github.io/OrthoFinder/download_and_install/)

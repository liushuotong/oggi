# oggi for Windows x64

Extract the entire ZIP into a folder. Double-click **oggi.exe** to open the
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
The portable installation can import existing OrthoFinder results with
`oggi.exe orthofinder --results-dir DIR`. Running a new whole-proteome
OrthoFinder inference requires a supported upstream platform. Optional tools
such as NCBI BLAST+ and MMseqs2 can be installed on Windows and added to PATH.
Automatic clustering considers the methods and evidence available in the run.
For natural-language use, configure the model endpoint as described in the
[project README](https://github.com/liushuotong/oggi#terminal-agent).

[DIAMOND v2.2.9 source](https://github.com/bbuchfink/diamond/tree/v2.2.9) ·
[OrthoFinder installation](https://orthofinder.github.io/OrthoFinder/download_and_install/)

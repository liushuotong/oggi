# oggi user guide

For the Rust preview, see [store tools and their file contracts](docs/tbtools-store-ports.md).
Run `oggi tbtools-map --manifest '#35'` to look up an entry and its parameter preset.
The existing Java bridge is a separate legacy path.

Starting with 3.0.0, `oggi species-tree` defaults to per-marker protein or
CDS gene trees summarized with ASTRAL-IV. Read the
[v3 migration notes](#upgrading-from-v200) for output paths and the
explicit setting for the previous concatenation workflow.

Version 2.0.0 adds optional Rust acceleration for preprocessing and local
synteny, automatic handling of gene IDs shared across assemblies, and a
consolidated user guide. Read the [v2 migration notes](#upgrading-from-v100)
before reusing an existing workflow or output directory.

```text
GFF + genome -> reduce -> identify -> target-family FASTA + assembly map
                              |
                              +-> subcoli -> observed collinear pairs
                              |
                              +-> cluster -> candidate partitions + comparison reports

proteomes / genomes -> busco -> species-tree -> assembly/species Newick
family protein alignment + gene tree --------> cluster -M tree / hog-tree
```

## Contents

- [Installation](#installation)
- [Command overview](#command-overview)
- [macOS desktop](#macos-desktop)
- [Terminal agent](#terminal-agent)
- [Quick start](#quick-start)
- [Inputs and identifiers](#inputs-and-identifiers)
- [Preprocessing and family identification](#preprocessing-and-family-identification)
- [Local synteny and the Rust backend](#local-synteny-and-the-rust-backend)
- [BUSCO and species-tree construction](#busco-and-species-tree-construction)
- [Clustering methods](#clustering-methods)
- [Family HOG inference](#family-hog-inference)
- [Whole-proteome OrthoFinder and HOG import](#whole-proteome-orthofinder-and-hog-import)
- [Evaluation and metric reports](#evaluation-and-metric-reports)
- [Constraints and evidence](#constraints-and-evidence)
- [Budgets, outputs, and resume](#budgets-outputs-and-resume)
- [Standalone wrappers](#standalone-wrappers)
- [Python interfaces](#python-interfaces)
- [Troubleshooting and migration](#troubleshooting-and-migration)
- [Development and documentation](#development-and-documentation)
- [Licenses and citation](#licenses-and-citation)

## Installation

For 3.3.0, install from the GitHub checkout on macOS or Linux. The source
environment includes Rust, FastTree and Matplotlib. The first terminal build
needs network access for Cargo dependencies and a working system linker.
On macOS, install the Xcode Command Line Tools with `xcode-select --install`.
Use an arm64 Conda distribution on Apple Silicon.

Use a Git checkout for a CPU installation. To include the optional GPU
tools, run the following command from the repository root.

```sh
git submodule update --init --recursive
```

The exact revisions are pinned in [external/fasttree_gpu](external/fasttree_gpu)
and [external/muscle_gpu](external/muscle_gpu). GitHub source ZIPs do not
contain the submodule contents.

For a macOS or Linux source installation, run from the repository root:

```bash
conda env create -f environment.yml
conda activate oggi
python -m pip install --no-deps -e .

oggi --version
oggi agents --smoke
oggi --help
oggi busco -h
oggi species-tree -h
oggi cluster -h
```

Run `oggi agents` in your analysis directory to open the terminal.
For a platform package, see [Build the local Conda channel](#build-the-local-conda-channel).

On Apple Silicon, the CLI and agent select the Rust preprocessor for reduce and MCScanX when installed or buildable with Cargo. To select it explicitly:

```bash
oggi reduce --fast --gff-dir gff/ --genome-dir genomes/ -o processed/
```

Inside the TUI, you can also pass `--fast` to `/workflow family` or `/workflow combined`
when starting from GFF and genomes. The tested arm64 environment resolved AGAT
0.9.2, whose Perl DB_File extension crashed during sequence extraction.
An existing assembly manifest can be passed directly to the workflow.

To update an existing source installation after pulling code:

```bash
conda env update -n oggi -f environment.yml
conda activate oggi
python -m pip install --no-deps -e .
```

A Python-only `pip install .` installs the Python dependencies and console
entry point, but not the external bioinformatics programs. The environment
file and conda recipe declare those programs:

| Program | Used by | Purpose |
| --- | --- | --- |
| AGAT | `reduce` | Longest isoform, protein extraction, BED |
| HMMER, DIAMOND | `identify` | Family-profile and reference-protein searches |
| DIAMOND | `subcoli`, `wgdi`, `mcscanx` | Protein searches for synteny |
| BUSCO | `busco` | Completeness assessment and single-copy markers |
| MAFFT, trimAl, IQ-TREE >=2, ASTRAL-IV | `species-tree` | Per-locus alignment, trimming, gene trees and species-tree summary |
| MCL | `cluster` MCL methods | Graph clustering |
| MMseqs2, CD-HIT | Sequence and hybrid methods; wrappers | Sequence clustering |
| OrthoFinder | Whole-proteome methods; wrapper | Whole-proteome orthology and HOGs |
| WGDI, MCScanX | Standalone wrappers | Collinearity |
| Rust toolchain | Optional native builds | `reduce --fast` and native subcoli library |

NumPy, pandas, SciPy, Biopython, scikit-learn, NetworkX, and hdbscan are
declared Python dependencies. To install these dependencies in an existing
Python environment, run `python -m pip install -e .` from the repository root.
Auto checks metric dependencies before starting expensive candidate runs.

<details>
<summary id="build-the-local-conda-channel">Build the local Conda channel</summary>

Build the Python wheel from the repository root. Build the shared Unix Python
package once on Mac or Linux, then build the platform package with
[rattler-build](https://rattler-build.prefix.dev/).
For Linux x86-64, install the Rust target with `rustup target add x86_64-unknown-linux-musl`
and pass `linux-64` to the helper below. For Linux ARM64 use
`aarch64-unknown-linux-musl` and `linux-aarch64`.

```sh
python -m pip wheel --no-deps . -w dist
python conda-recipe/build_unix_tools.py osx-arm64  # select your Unix platform
# Build this binding locally if python-quickjs 1.19.4 is unavailable for the target.
rattler-build build -r conda-recipe/quickjs/recipe.yaml -c conda-forge --output-dir dist/conda
rattler-build build -r conda-recipe/core/recipe.yaml -c conda-forge --output-dir dist/conda
rattler-build build -r conda-recipe/recipe.yaml -c conda-forge -c bioconda --output-dir dist/conda
```

For Windows, first run `python packaging/windows/build.py --output dist/oggi-3.3.0-windows-x64-cli.zip`
on Windows. The platform recipe packages that archive. For a cross-build, pass
`--target-platform win-64` to the last command.

Run the following command from the directory containing `dist/conda`. Conda selects the package for your platform.

```sh
conda create -n oggi -c ./dist/conda -c conda-forge -c bioconda --override-channels oggi=3.3.0
conda activate oggi
oggi --version
```

Conda packages contain the CLI and terminal agent. The graphical desktop is
installed separately. Windows x64 includes a private Python runtime, DIAMOND, PyHMMER and MCL.
Mac and Linux include the compiled terminal and fast GFF tools. They use native Conda dependencies, including OrthoFinder and
MMseqs2. On Intel Mac the ASTRAL-IV step requires a separately supplied
`astral4` executable. See the [Windows guide](packaging/windows/README.md).

</details>

## macOS desktop

After installing the Python environment, run the [desktop build commands](README.md#macos-desktop).
macOS, Windows and Linux share the React and TypeScript desktop in `desktop/electron`.
Development builds on macOS 14+ use Cargo, the selected Python interpreter
and Node.js with npm. The packaged disk image has its own runtime.

Use **Automations → Workflow design** to edit the diagram on the right. Select a
node to edit its name and dependencies. The plant example is a design, not
an execution record. Export to JSON to keep manual edits across sessions.
Prepare workflow opens a draft in the same panel. Generate plan with AI sends it for review. Execution requires a separate confirmation.

**Settings → Genome library** lists annotated plant
RefSeq references by family. Download selected assemblies to
`~/.local/share/oggi/genomes` or ask in chat. Each assembly has version-matched
genomic FASTA, protein FASTA, GFF3 and a provenance record. Keep compressed
originals intact. The existing reduce command requires uncompressed genome
and GFF files with matching stems in separate directories.

| Task | Where to go |
| --- | --- |
| Change language or theme | Settings → General |
| Configure a provider | Settings → Models and accounts |
| Edit global or project guidance | Settings → Instructions |
| Inspect a Newick file | Tools → Newick (source text) |
| Inspect tool output, timing and errors | Expand the activity row in a conversation |
| Start a separate terminal session | Settings → Workspace → TUI |

On macOS, scheduled launchd tasks run while you are logged in, even after
the window closes. The desktop model picker uses your configured connections.
Remove a provider in **Models and accounts**, or expand **Manage models** to
remove an individual model. Switch away from a current or default model first.
Removing an imported connection leaves the original account and CLI files intact.

### Install and use skills

Open **Settings → Plugins & skills → Skills**. Import a skill from the local
Codex directory or choose a folder (or a single `SKILL.md` file). Choosing a folder
copies the complete skill package (`SKILL.md` together with `references/`,
`scripts/` and `assets/`); choosing one `SKILL.md` file copies only that document.
Files are written into the user configuration directory using an atomic directory
move. Symbolic links, credential-like text in package files, packages over 32 MB
or over 2,000 files are rejected, and installation never runs scripts or copies
outside files. An existing skill with different contents (including reference
files) must be removed or renamed first; reinstalling an identical package is a
no-op. Bundled skills are read-only. Removing a user skill preserves the original
source and moves the whole managed folder (including any added files) out of the
active catalog.

In any project, use **+ → Use skill**, type `@` to see suggestions, or send
`/skill NAME TASK`. The selected instructions accompany the task sent to
the active model. Send `/skills` to list names or `/skills NAME` to inspect
the local document. A local shortcut, if configured separately, runs only
when you send a matching request. You can also ask in ordinary language, for
example `Check the load on HOST`, with a locally configured host label. Each
check uses a fixed read-only operation. Only the local dispatcher starts it.
Ambiguous requests show choices, and plan mode previews the check. Leaving
plan mode does not start a connection by itself. The result is displayed
locally and stays out of the model conversation.

The MCP tab imports trusted JSON configurations containing a `servers` or
`mcpServers` object. Import does not launch a process. Invoking a configured
service may start local programs. Keep credentials outside the file.

### Live model activity

The desktop groups consecutive reasoning and tool calls within each turn.
Choose **Settings → General → Reasoning and tools**. **Standard** shows a
one-line preview during reasoning and collapses it on completion. **Compact**
keeps progress and elapsed time visible. [**Detailed**](assets/screenshots/activity-detailed.png) expands available
reasoning and tool output. You can also expand a group by hand. Failures,
blocked actions and requests for permission stay visible in all three modes.
Changing this preference only changes the display.

For supported ChatGPT models, oggi requests a reasoning summary automatically
when model activity is enabled. The selected reasoning effort is preserved.
Summaries may be absent on individual requests. Only the public summary is
displayed, and prior chats cannot recover summaries that were never returned.

New desktop chats restore tool steps from the local trajectory when the
message position is known. Reasoning history retains up to 250 entries and one million
characters per conversation, with a limit of 131,072 characters per entry.
It is separate from the transcript used to restore model context and from
manual workspace exports. Older conversations cannot recover missing events.

### Chat context menu

Right-click a message to copy the selection, rendered text or Markdown.
Right-click a web link to copy its address or open it. Quoting appends the
selected text to the current draft without sending it. To revisit a saved
conversation, right-click its sidebar entry, copy its local chat link, then
paste it into the oggi composer and press Enter. The link looks up a chat
in recent local projects. It does not publish, sync or upload a transcript.

### Compacting conversations

Open the model menu, choose **Context**, then **Compact now**, or send
`/compact`. A shortcut ring appears beside the model at 80% context usage. The desktop defaults to the current model for summaries. This can
use tokens. Choose **Local only** to keep excerpts without calling a model.
Short exchanges and unsuccessful summaries use local excerpts. The transcript
stays available. A compacted request retains recent dialogue and refreshes the
current plan and result state. Older tool output may require another lookup.

Automatic compaction runs after a completed turn at the selected history
threshold. Choose **Auto** to reserve 20% of the reported model context for
output and allow for the system prompt. With no reported or manual limit,
Auto uses a 160,000-character history threshold. A fixed character count
is capped by a known context limit. The
indicator reports history size before and after compaction. These are
character counts, independent of previously billed requests.

The context panel estimates message, summary, tool and instruction sizes from
their encoded lengths. The last reported input comes from the usage log and
can differ from that estimate. If a connection reports no model window, the
panel displays an assumed 1,000,000 tokens for usage estimates. The pencil button
edits this limit for the current endpoint and model; **Clear** returns to the
automatic value. A manual limit affects usage estimates, the compaction
threshold and the request budget. Changing the compaction method applies to the next
compaction and keeps the previous summary available.

The context panel also shows the session's reported input-cache totals and the
share of input tokens served from the provider's prompt cache. The count shows
requests with cache data and all requests. A dash marks unavailable counters.

### Trajectory

With a conversation open, choose **Trajectory** beside the title. The view
lists one row per user message, answer, reasoning display, tool call,
compaction and model request, grouped by turn. Use the search box to
find a record; select it to see its text, output, status,
elapsed time, model or reported token counts. Recent activity is stored with
the conversation and request totals come from the local usage log after a
restart. Conversations saved before this view was added show their visible dialogue.

Above the records, three lanes (input, model and tool) show the records in
call order, one block per record. Click a bar to open its record. The
inspector shows the record's absolute UTC+8 time.

### Research in project chat

For questions about project CSV and TSV files, the agent can check column
names, filter by exact field values and compute counts or numeric summaries
by group. The calculations run locally on files up to 32 MiB. Headers,
group labels, filters and summary values can reach the selected model.
Do not use this feature on sensitive or identifying data. The tool does
not send raw rows. A missing numeric observation counts toward the group
size and missing count, and is omitted from the sum and mean.

Start in a project conversation. For example, with a small CSV in the project,
send `开始自主研究，比较 sample.csv 中各组的观测值，最多 2 轮。`
You can also use `/research` followed by a request in English. Name a target
journal, supply DOIs, or include `search terms: public keywords` on its own line.
The plus menu offers **Research → Sources and models** for explicit selections.
The automation view shows live progress and opens the originating conversation.

#### Flow diagram, per-substep skills and approval

**Automations → Research** opens **Flow & skills** by default (the former log is
available under **Activity timeline**). The diagram follows the four-stage
research pipeline: brief, literature and evidence map, question selection with
re-propose/approve/stop branches, and iterative research and manuscript writing
with parallel evidence/analysis lanes and accept/stop/revise loop branches.
Clicking a substep card or a branch opens its editor; live status, bound skill
chips and produced files come from `step_states` and `step_artifacts` on each job.

Every one of the 24 substeps has a `skills` list that is empty by default, plus
editable hard constraints. Bound skills load their full `SKILL.md` body only into
that substep's model calls, never into unrelated substeps or global chat. When a
bound skill package has `references/` or `assets/` text files, the model can
request specific relative paths with `skill_resources`; local code resolves only
skills bound to that substep, rejects traversal and symlinks, caps file size and
count, checks for credentials and supplies the text on a follow-up call. Skill
scripts are listed nowhere as executable and are never run by the coordinator.
For local-only or gate substeps, binding a skill or adding an instruction runs one
extra advisory review call over the local result summary; default runs without
skills make no extra model calls.

Hard constraints per substep are `instruction` (extra rules), `output_format`
(`default`, `json`, `markdown`, `text`), `required_fields` (non-empty JSON fields,
dot paths allowed), `must_include`, `must_avoid` (case-insensitive), `max_retries`
(0–3) and `enabled` (only optional steps can be disabled; question and manuscript
review gates cannot be turned off). Local validation runs after each model
return: rejected answers are never cached or passed downstream, feedback retries
are counted in usage, and exhausted retries pause the job so you can edit and
resume. Model call caches also bind the composed prompt, round, goal and source
identity; changing a step's skills or rules re-runs that step and invalidates
later cached stages in the round. Files are immutable: re-running a step with new
content writes `-v2` (and higher) versions instead of overwriting earlier files.

### Project research from the terminal

Run the following commands from the same workspace as the desktop. Both clients
read the same conversations, plans, skills, review decisions and output files.
Use `oggi tools --json` for the command inventory. External programs must be
installed separately. The desktop exposes the two legacy TBtools adapters
when the selected Conda environment provides them. The app ships native tools.

```bash
oggi research cycle list
oggi research cycle profiles
oggi research cycle pipeline
oggi research cycle workflows
oggi research cycle plan "Compare the groups" --file observations.tsv --rounds 2
oggi research cycle show DRAFT_ID
oggi research cycle approve DRAFT_ID --revision REVISION
oggi research cycle status STUDY_ID
oggi research cycle limits STUDY_ID --minutes 60 --tokens 200000
oggi research cycle resume STUDY_ID
```

`plan` creates a local reviewable draft. Use the revision printed by `show`
after checking the draft. `edit DRAFT_ID overrides.json` refreshes that revision.
Use `start` for a new cycle, `discover` for question selection, and
`outline`, `draft` or `review` for writing tasks. Repeat `--file` for individual
materials. The optional `--options` JSON accepts author and reviewers as
profile selections with `id` and `model` fields, and a boolean `parallel`.
Use `--workflow-id` for a saved analysis workflow. Attached workflows run
after the scientific question passes review. Interrupt a foreground study
with Ctrl+C. Change live limits in the owning conversation. Another process
can inspect progress and adjust limits after the study pauses.
The terminal workbench also understands `/research --plan TASK`, `/research TASK`
and `/discover TOPIC`. The existing `oggi research start` interface continues
to handle registered hypothesis tests.

Project defaults are stored in `.oggi/research-pipeline.json`
(`{"version":1,"steps":{...}}`); the toolbar supports JSON import/export and reset.
Skill bindings accept installed names, Codex skill names, project skill names
(`.agents/skills`, `.claude/skills`, `.codex/skills`) or explicit skill folder /
`SKILL.md` paths, all checked when saving.

From **Research → Research cycle** (or `/research` mode in chat), **Preview flow &
approve** creates a local draft without model calls and opens its approval banner.
Editing any substep in draft mode refreshes the draft and issues a new approval
token. **Approve & start** runs the exact approved snapshot only if the token
still matches the goal, saved text sources, model endpoints, step config, selected
images and bound skill materials. If a skill or image changed, review the
material and refresh the token. In chat, `/research --plan TASK` also saves a draft and returns a draft ID
without starting. An explicit start message in chat or **Start research now**
runs immediately under current project defaults, and continuing a paused study
applies saved project defaults to steps whose prompts changed.

The research form also has a **Loop and budget limits** box: iteration round cap
(`Fixed cap` or `Unlimited`), time budget (minutes or unlimited), token usage cap
(blank/unlimited or a value) and question re-propose batch cap (default 2, 1–50).
`Unlimited` rounds are stored as `limit: null`; text such as `不限轮数` or
`unlimited rounds` does the same, and numeric text is no longer clamped at 10
rounds. In **Automations → Research**, the overview's **Adjust limits** button
changes round/time/token limits on a running study immediately (applied at the
next budget checkpoint and round check) or writes them to a paused/limit-stopped
study. A job stopped at its round cap resumes at `round + 1` once its limits
allow another round. A job stopped by its time or token budget resumes in its
current round. You can save limits and choose **Save & resume study**
directly from that dialog. Unlimited-round runs still stop on review approval,
a stop verdict, missing-evidence/review blocks, or manual pause; when time and
token budgets are also unlimited, the stale-evidence guard (two rounds with no
new evidence and no requested experiments) and manual controls remain active.

Use `/discover --through 2024 --batches 3 urban heat island` for question discovery
without drafting or accessing project materials or conversation history. Repeat
`--exclude-doi DOI` to mask specific works using DOI and title metadata. The cutoff
applies to retrieved records. It cannot remove model training knowledge or catch
every related version. Default limits are 3 batches and 45 minutes (maximum 8
and 180). The first accepted question ends discovery. A rejection is recorded.

Online research resolves subject names, aliases, field and competing meanings
from the public topic. If the intended meaning is unclear, add a field or a
full name and restart. Only candidates with contextual support seed citation
search. The model must point to both subject and context in the returned title
or abstract before a paper enters the evidence map. The per-search JSON records
the retrieved catalogue, screening decisions, search errors and incomplete pages.
The initial search covers individual subjects, broader concepts and the user's
question. Missing abstracts in citation chains are retrieved in batches.
After a rejection the next batch receives the previous independent search
and up to 16 additional screened records. Related studies can motivate a
comparison but do not satisfy the direct-source requirement for approval.
Screening can miss indirect evidence or unknown synonyms. Check the original
papers before inferring novelty. Explicitly supplied examples are kept separate.

Research starts with a scientific question review. The lead proposes three
alternatives. The primary reviewer evaluates prior work, scientific significance,
discriminating evidence, sampling units and feasibility. If none pass, a second
batch is proposed. If both fail, the study stops before computing or drafting.
With no reviewer selected this is a separate call to the same model. A missing
secondary opinion is recorded and never counted as approval.

Use `/web PUBLIC KEYWORDS` for a stand-alone lookup. Research requests can
specify `search terms: PUBLIC KEYWORDS`, a target journal and a reference DOI
or PMCID. Scholarly searches use Crossref and Europe PMC. Web leads come
from Wikipedia or, if configured, Brave Search via `BRAVE_SEARCH_API_KEY`.
Online research can derive short public keywords from the request. Use
`offline` to disable literature and web requests. This does not turn remote
model connections into local models. Use only data appropriate for the selected
providers. An example from an earlier user message is resolved only when the
request refers to an example and history is enabled.

A selected visual model can inspect local images, PDF pages and accessible
open-access figures. Add these using the research source picker or quote their
project-relative paths. Up to 8 inputs, 96 KB total for text and tables,
32 MB per image or PDF, 80 pages per PDF. The first compatible reviewer or
lead receives rendered images. The team shares notes and figure reviews.
Missing artwork and unverified journal guidelines must be checked manually.
Published layouts are examples and carry no authority as submission rules.

Each round records analyses and draft-specific figures. Local table measurements
include summaries, distributions, rank and Pearson associations, rank residuals
with controls and group effects, and leave-one-group-out checks. Reviewers can
request follow-up measurements. The designer can write a bounded QuickJS
function to compute novel marks from tables. It has no filesystem or network
bindings. Generated views are exploratory and need independent numeric review.
Raw table rows stay in the local calculation. Aggregates, chart pixels, text
attachments and optional conversation excerpts can reach the selected models.
Generated Python notes are not executed.

Open Automation → Research to inspect the versioned manuscripts, figures,
sources and screening reports. The `manuscripts/` directory contains Markdown,
LaTeX and vector figures. Tectonic or XeLaTeX on PATH compiles each writing
round to PDF. The first compile can require a network connection for packages.
For Chinese use xeCJK and Songti SC, Microsoft YaHei or Noto Serif CJK SC.
Keep each TeX source alongside its figure PDFs. If compilation fails, the
source and the error state remain available. PDF input needs pypdfium2.

Use `pause research`, `resume research` or `stop research` in the original
conversation. The default limits are three rounds and 30 minutes. Specify
a budget such as `20000 tokens` to check reported usage between calls.
The last call may exceed a limit. Missing usage stops a token-limited job.
Private restart records live next to the saved conversation.

## Command overview

| Command | Input | Main result |
| --- | --- | --- |
| `oggi agents` | Analysis workspace and a task or draft commands | Reviewable plan, per-step logs and run record |
| `oggi reduce` | Matching GFF and genome directories | Per-assembly GFF/PEP/BED and manifest |
| `oggi identify` | Assembly manifest, HMMs, reference proteins | Family FASTA and gene-to-assembly map |
| `oggi subcoli` | Manifest and family map | Window hits, significant blocks, anchor pairs |
| `oggi busco` | One FASTA, FASTA directory, or manifest | Per-assembly BUSCO results and tree-input manifest |
| `oggi species-tree` | Existing BUSCO outputs, optional matching CDS FASTAs | Single-copy loci, gene trees, species/assembly tree |
| `oggi cluster` | Target-family FASTA and explicit map | Clusters, diagnostics, comparison reports |
| `oggi orthofinder` | Complete proteomes or an existing result | OrthoFinder analysis or HOG table conversion |
| `oggi cdhit / mmseqs / wgdi / mcscanx` | Wrapper-specific inputs | Tool-specific outputs and converted tables |
| `oggi paper-tables / compare-loci` | Article DOI or saved tables and identification results | Table archive and locus-level comparison |
| `oggi family-counts / figure` | Membership, cluster assignments, matrices, trees or feature tables | Labeled count matrix or editable PDF/SVG |

For copy-number and presence/absence heatmaps, use
`oggi family-counts --members hits/gene_to_assembly.tsv --assessed-manifest completed.tsv --panel-manifest panel.tsv -o counts.tsv`.
Both manifests need an `assembly` column. The completed list defines assessed
assemblies, including zero-hit assemblies. The optional full panel sets column
order and marks unassessed assemblies as `NA`. Omit the full panel for occupancy
and pan/core curves, which require complete rows.

### Terminal agent

Use `/instructions` to list the active instruction files. Use `/init` to create a
workspace AGENTS.md without overwriting an existing file. The agent reads
global guidance from `~/.config/oggi` and project guidance from the Git root
through the working directory before each model turn. AGENTS.override.md
takes precedence in its directory. A separate limit of 32 KiB applies to
global and project guidance. Active instructions go to the selected model.
Keep credentials and private data out of them.

Press `Ctrl+O` to expand tool activity and model-provided progress. The terminal
and desktop can show streamed text as it arrives. With other providers the
interface reveals the completed reply progressively.


Start `oggi agents` in your analysis directory, or select one with
`oggi agents --workspace DIR`. A single terminal session can carry a family
analysis from genome annotations to clusters, or run one program against files
you already have. For example, the family workflow passes the FASTA and
gene-to-assembly map from `identify` and the collinear pairs from `subcoli` to
`cluster`. The combined workflow also supplies a BUSCO-based species tree. For phylogeny and combined recipes, use `--offline` with a local BUSCO lineage and `--tree-method fasttree` to request FastTree instead of IQ-TREE.

**Planning.** Enter `/plan` to start planning or review the current draft.
Add a goal to start immediately, for example
`/plan Outline a gene-family analysis for these assemblies`.
Refine the design in conversation. Use `/workflow` to draft commands from the
previous reply, or `/workflow TASK` to add requirements. The agent prefers
existing oggi tools and reports missing inputs. Use `/plan off` to leave
planning mode without running the draft. The planner can
list local files, look up command arguments and ask for missing inputs.
File searches start in the current project. You can also specify an absolute
directory, a parent directory, `~`, or `$CODEX_HOME/skills` without switching
projects. The configured model receives matching names and paths. Searches
return up to 80 files and 40 exact folder names across 8,000 directories.
For hidden folders, caches and macOS Library, specify the directory directly.
File contents, execution approvals and result previews have separate controls.
It draws on the same tool registry as the executor. oggi commands expose their
own argument parsers, and standalone tools use installed help or built-in
usage notes. Sessions start without loading skills. The resulting draft lists
the commands in execution order, with their arguments and declared files.

**Subagents (experimental).** Ask, for example, “Have one subagent check the paper's member table and another inspect the saved identification results. Explain any difference in the locus counts.” The planner can delegate up to three independent questions per turn to the current model and combine their findings. Subagents can search sources and inspect workspace entries and recorded outputs. Execution stays in the main session.

**Checking and running.** Use `/plan` to review the draft and `/check` to see
which inputs exist, which will come from an earlier step, and whether each
standalone executable is available. After you confirm the displayed plan in the conversation, the local executor
repeats the check and runs the steps in order. It checks declared output files
and records each step's status. Use `/results` to find the logs and
`.oggi/agent-runs/<run-directory>/run.json`. The planner can preview recorded
outputs from completed steps when you ask a follow-up question.

The terminal renders Markdown in assistant replies, including headings, lists,
code blocks, links and tables. To read a Markdown file locally, enter
`/md README.md` or `/md path with spaces/notes.md`. Paths are relative to the
analysis workspace or absolute. Use the arrow keys or Page Up / Page Down to
scroll, and Esc to return to the conversation. Opening a document uses no model
tokens. Building this frontend requires Rust 1.88 or later.

Use `fetch-plant` to retrieve plant data. Changing provider resets the model context.

Configure a provider with `/api` (DeepSeek needs only a key), switch models with
`/model`, and adjust supported thinking levels with `/effort`. The footer shows
cumulative input cache usage when reported by the provider. Use `/usage` for the latest request. A dash indicates no reported measurements.
Use `/workspace` to browse folders, `/cd PATH` to switch with Tab completion,
`/cd -` to go back and `/pwd` to display the current directory.
Use ↑ and ↓ in the main input to recall commands and questions from this session.
Use `/skills` for family figures, including pan/core accumulation curves. Ask the assistant to read a configured MCP resource or apply a server prompt, or browse servers with `/mcp`. The MCP client reads `~/.config/oggi/mcp.json` or a JSON, JSONC or TOML configuration selected with `OGGI_MCP_CONFIG` and supports stdio, Streamable HTTP and SSE. Use `/mcp resources SERVER` or `/mcp prompts SERVER` to browse a server in the terminal. Other MCP clients can launch `oggi mcp serve` over stdio. Install optional wheel extras with `pip install "oggi[figures,mcp]"`.

Open **Tools** in the toolbar or enter `/tools` in the desktop chat. Search by original name, ID or command.
The TBtools badge identifies native ports within each category. Filter by TBtools to see them all.
Choose a category or page, select a workspace input and a new output, then check the preview.
Add the command to your plan for review and execution or place it on the workflow canvas.
Desktop builds use the native Rust executables. Some modes require additional tools or network access.
See the [store mapping](docs/tbtools-store-ports.md) for supported operations and limits.

Completed family analyses can save a testable hypothesis and its supporting observations alongside the run manifest.

Ask about papers by topic or use `/literature TOPIC` to search Europe PMC and Crossref. Follow up on a DOI to check a claim against article passages, figure captions and tables when available. The composer highlights Markdown as you type. Sent questions and replies render Markdown. Use Ctrl+J to insert a newline.

Send a follow-up with Enter while a turn runs. `Ctrl+O` expands tool activity and provider-shared thinking inline with each turn. Queued follow-ups keep their own replies. DeepSeek streams this text as it arrives.

Conversations are saved locally after each turn. Open `/workspace` and choose a
folder to see its chats, or use `/resume` to search the current workspace.
Use `/new` for a fresh conversation. See [Conversation history](oggi/agents/README.md#conversation-history).
Ctrl+Z undoes a draft edit and Ctrl+Y redoes it on macOS and Windows.
After a repeated command sequence, Tab inserts the suggested next command for review. Enter sends it.

Custom Chat Completions and Claude Messages take a base URL and model ID.
The extended chat catalog uses the [pi-ai SDK](https://github.com/earendil-works/pi/tree/v1.8.0/packages/ai).
With Node.js 22.19 or later installed, run the following once. A compatible
managed pi installation can supply the same runtime. Set `OGGI_PI_AI_ROOT`
to use an alternative prefix containing `node_modules`.

```sh
npm install --prefix "$HOME/.local/share/oggi/pi-ai" --ignore-scripts --save-exact @earendil-works/pi-ai@1.8.0
```

The catalog includes chat providers supporting API keys or platform credentials.
Cloud providers use their usual project, region and credential settings.
Each provider has a separate local profile under `~/.config/oggi` (or
`XDG_CONFIG_HOME`). An existing `api.json` opens as Custom Chat Completions.
Blank input keeps a saved key for the same endpoint. Ctrl+U in the key field
clears it on save.

For environment-based configuration without a saved profile, set `OPENAI_COMPATIBLE_BASE_URL` (including
the provider's version prefix when required), `OPENAI_COMPATIBLE_MODEL`,
and `OPENAI_COMPATIBLE_API_KEY` if the provider requires authentication.
The configured endpoint receives the conversation and requested tool
observations. The command palette (Ctrl+P), built-in workflows and manual
drafts also work offline.

On macOS or Linux, enter `/login` to use your ChatGPT plan, or `/login codex`
to use an existing Codex CLI login. Check the account with `/account`. Account
errors stay on the selected provider. See the [agent sign-in guide](oggi/agents/README.md#model-access).

For example, with matching inputs in the workspace, enter the following
commands in the TUI. The second run searches the resulting family FASTA with
standalone BLASTp.

```text
/workflow family --gff-dir gff --genome-dir genomes --hmm family.hmm --ref refs.faa -o results
/plan
/check
/run
/add blastp -query refs.faa -subject results/family/gene_family.fa -outfmt 6 -out hits.tsv
/check
/run
/results
```

Use `/tools` to browse tools by biological task, `/help TOOL` for usage, and
`/clear` to discard a draft. The `family`, `phylogeny` and `combined` recipes
also accept an existing reduce manifest. The Rust TUI builds on first launch
with Cargo and reuses its cached binary. Set `OGGI_AGENT_TUI_BIN` to use an
existing build. See the [agent implementation guide](oggi/agents/README.md)
for the Python and Rust entry points.

Use `oggi <command> -h` for the current arguments. From an uninstalled source
checkout, use `python oggi.py <command> ...` in the configured environment.

**The implemented species-tree command is `oggi species-tree`. There is
currently no `oggi tree` alias.** Also distinguish:

| Interface | Meaning |
| --- | --- |
| `oggi species-tree` | Build a species/assembly tree from BUSCO protein or CDS gene trees |
| `oggi cluster --tree` / `--species-tree` | Supply an existing species/assembly tree |
| `oggi cluster --gene-tree` | Supply an existing target-family gene tree |
| `oggi cluster -M tree` | Cluster genes using gene-tree distances |
| `oggi cluster -M hog-tree` | Infer family HOGs using both trees and an explicit outgroup |

## Quick start

Run from one working directory. Supply a profile and reference proteins for
the **same family**; the filenames below are placeholders for your inputs.

```bash
# 1. Keep representative isoforms and prepare matching proteins/BED files.
oggi reduce --gff-dir gff/ --genome-dir genomes/ -o processed/

# 2. Identify the target family; -o is a DIRECTORY.
oggi identify \
  --manifest processed/assembly_manifest.tsv \
  --hmm family.hmm --ref family_reference.faa \
  -t 16 -o results/family

# 3. Assess local synteny; -o is an output PREFIX.
oggi subcoli \
  --manifest processed/assembly_manifest.tsv \
  --id-table results/family/gene_to_assembly.tsv \
  -U 10 -D 10 -t 16 -o results/family_synteny

# 4. Compare available methods on the target family.
oggi cluster \
  -i results/family/gene_family.fa \
  --gene-map results/family/gene_to_assembly.tsv \
  --collinear-pairs results/family_synteny.collinear_pairs.tsv \
  -M auto --target hog -t 16 -o results/family_auto
```

This auto example needs no precomputed family tree: it evaluates clusters using
protein-composition distances. Graph methods can generate a target-only MMseqs
search when `--similarity` is omitted. To use phylogenetic distances instead,
add `--gene-tree /path/to/family.treefile` after separately generating a family
alignment and gene tree.

The two commands below build a species tree independently of the target-family
analysis. All samples must use the same appropriate BUSCO lineage and version;
`viridiplantae_odb12.2` is an example.

```bash
oggi busco \
  --manifest processed/assembly_manifest.tsv \
  --mode proteins --lineage viridiplantae_odb12.2 \
  --threads 32 -o results/busco

oggi species-tree \
  --manifest results/busco/busco_manifest.tsv \
  --threads 32 --jobs 8 -o results/species_tree
```

The final tree is `results/species_tree/05_astral/species_tree.treefile`.
It can supply `cluster --species-tree`; it cannot replace a family `--gene-tree`.
Read `selection.json` and `SUMMARY.md` before using any selected clustering.

## Inputs and identifiers

Use tab-separated files and preserve IDs exactly, including transcript suffixes,
leading zeros, and the literal string `NA`.

| File | Required structure |
| --- | --- |
| Reduce manifest | Header `assembly`, `pep`, `bed`; one row per assembly |
| BUSCO input manifest | Header `assembly` and `pep` / `genome` / `transcriptome` for the selected mode, or fallback `fasta` |
| Species-tree manifest | Header `assembly`, `busco_dir` |
| Gene map | `gene_ID` and `assembly_ID`; `identify` writes a headerless two-column map, which `subcoli` consumes directly; `cluster` accepts headered or headerless maps |
| Protein FASTA | First whitespace-delimited header token is the gene ID |
| BED | Chromosome, start, end, gene ID in the first four columns; AGAT BED12 is accepted |
| Search hits | Twelve outfmt-6 columns: `qseqid sseqid pident length mismatch gapopen qstart qend sstart send evalue bitscore` |
| Collinearity | Two-column pairs or supported MCScanX/WGDI/oggi block files |
| Species tree | Newick tips match assembly IDs |
| Family gene tree | Newick tips match target protein IDs |

**An assembly prefix is not required when protein IDs are already globally
unique.** `identify` checks all input proteins, including genes outside the
target family. If any ID appears in more than one assembly, it prefixes every
protein and BED gene ID with `assembly_`. Within-assembly duplicates or collisions
remaining after prefixing are errors.

Source proteins and BED files remain intact. Prepared copies and an absolute-path
manifest are cached in `.oggi_unique_ids/` beside the original manifest.
`subcoli` applies the same preparation, so both commands can use the original
reduce manifest. Reuse the newly generated family FASTA/map downstream and
regenerate old similarity, tree, and collinearity inputs if their IDs changed.
The unified cluster interface always requires an explicit complete map and
never guesses assembly membership from gene prefixes.

Reduce writes absolute paths and publishes the manifest after processing all
matched assemblies. For portable input sets, use paths relative to the
manifest. Identify, subcoli and BUSCO also accept paths relative to the working
directory and reject ambiguous matches. Species-tree manifest paths are relative to that manifest.

## Preprocessing and family identification

### Reduce

```bash
oggi reduce --gff-dir gff/ --genome-dir genomes/ -o processed/
oggi reduce --gff-dir gff/ --genome-dir genomes/ -o processed/ --skip-existing
```

GFF/genome filenames are matched by assembly basename. The default AGAT workflow
keeps the longest isoform, extracts sequences, and converts the filtered GFF to
BED. Primary outputs are `<assembly>.gff`, `<assembly>.pep`,
`<assembly>.bed`, and `assembly_manifest.tsv`. `--skip-existing` reuses an
assembly only when GFF, PEP, and BED all exist and are nonempty.

Use the optional Rust implementation with:

```bash
oggi reduce --gff-dir gff/ --genome-dir genomes/ -o processed_fast/ --fast

# Or build the bundled source explicitly.
cargo build --release --offline --locked --manifest-path reduce_rs/Cargo.toml
oggi reduce --gff-dir gff/ --genome-dir genomes/ -o processed_fast_explicit/ \
  --fast --reduce-rs reduce_rs/target/release
```

`--fast` must be explicit. Lookup uses `--reduce-rs` or `OGGI_REDUCE_RS`
authoritatively; otherwise it tries the workspace release directory, `PATH`,
the source-versioned cache, then a one-time offline Cargo build. A location must
provide all three binaries. Failed lookup/build stops with instructions.
`OGGI_REDUCE_CACHE` overrides the cache base; installed sources are not modified.

The Rust implementation supports the three paths needed by oggi, with documented
annotation-repair differences from AGAT. It does not perform the large-genome
FASTA rewrapping needed by Bio::DB::Fasta. Record the engine used, especially
when synthetic `agat-*` IDs are generated. Detailed supported semantics,
deviations, and historical dataset-specific benchmarks remain in
[reduce_rs/README.md](reduce_rs/README.md).

Both engines extract proteins directly from CDS with `-p` and produce the
primary GFF/PEP/BED outputs; the current reduce command does not write a separate
CDS FASTA.
`--reduce-rs` / `OGGI_REDUCE_RS` alone do not enable Rust. The old `--no-fast`
and `--fast-mode` spellings are not accepted.

### Download plant family inputs

Use `oggi fetch-plant --search "Arabidopsis thaliana pan-genome"` to find papers and dataset candidates. Follow a publication with `--paper-doi` and list deposited files with `--dataset-doi` (Figshare and Edmond).

The bundled `fetch-plant` plugin prepares inputs for `identify`. In the agent,
ask it to download public data for a named plant and identify a protein family.
Review the proposed species, Pfam accession and commands before approving.

```bash
oggi fetch-plant --species arabidopsis_thaliana --pfam PF00101 -o rbcs_inputs
oggi identify --manifest rbcs_inputs/assembly_manifest.tsv --hmm rbcs_inputs/family.hmm -o rbcs_results
```

The plugin retrieves the complete annotated proteome and matching gene
coordinates from a numbered Ensembl Plants release (default 62), the Pfam
profile from InterPro. Repeat `--reference ACCESSION` to download a selected panel of same-species reviewed UniProt proteins.
Use `--release` to select a release or `--reference` to request a particular
reviewed UniProt accession with that Pfam annotation. Each gene contributes its
longest annotated translation. The input directory retains the source URLs in
`sources.json` and the downloaded files. Count distinct locus IDs in the
result's `gene_to_assembly.tsv`.

### Identify

```bash
oggi identify --manifest processed/assembly_manifest.tsv \
  --hmm family.hmm --ref family_reference.faa \
  -E 1e-5 -e 1e-5 -t 16 -o results/family
```

`--hmm` and `--ref` accept comma-separated files. Candidates must pass every supplied profile file. Optional BLASTP searches record supporting hits. Use `--require-reference` to also require a hit to each reference file.
It uses HMMER `hmmsearch` and DIAMOND `blastp`. An all-assembly zero-hit result
is an explicit error.

`-o` is a directory containing `gene_family.fa`,
`gene_to_assembly.tsv`, and per-assembly search results. It is not a prefix
producing `<out>.family.fa`. The combined FASTA contains family members only. `locus_evidence.tsv` records the selection and reference support for every assessed locus.

In `oggi agents`, review literature-backed BLASTP references and add or remove accessions before running. `paper-tables` archives DOI-verified PMC tables. If PMC HTML lacks usable tables, the fallback preserves Europe PMC JATS XML and generates a labeled HTML preview. `compare-loci` checks a selected column against the member file and per-locus evidence, recording shared, unmatched and unassigned entries. `reference_support.json` gives the three evidence groups and the loci supported by each query alone. Pass `--reference-paper ACCESSION=DOI` to keep a chosen protein’s literature source with the download.

## Local synteny and the Rust backend

```bash
oggi subcoli \
  --manifest processed/assembly_manifest.tsv \
  --id-table results/family/gene_to_assembly.tsv \
  -U 10 -D 10 --pvalue 0.2 -t 16 -o results/family_synteny
```

For each family member, `subcoli` collects neighboring genes from its assembly
BED, searches the pooled windows all-vs-all, and tests cross-assembly family
pairs with a direct hit for membership in significant collinear blocks.
`--blast windows.blastp` supplies precomputed window hits and skips window
FASTA/search generation. `--max-pairs` limits pair testing for debugging.

| Output suffix | Content |
| --- | --- |
| `.window.fa` | Pooled window proteins when search generation is enabled |
| `.window.fa.blastp` | DIAMOND window hits |
| `.known_pairs.collinearity.tsv` | Tested family pairs, block membership, scores, p-values, sizes |
| `.collinearity.raw.txt` | Significant blocks in WGDI/MCScanX-style text, deduplicated by anchor set |
| `.collinear_pairs.tsv` | Deduplicated significant anchor pairs for `cluster --collinear-pairs` |

Only target-family genes enter clustering, even when construction evidence
contains window neighbors. Window search e-values depend on the restricted
database; retain search settings with any reused hits.

The optional Rust shared library accelerates forward/reverse anchor dynamic
programming. Python retains CLI/I/O, hit ordering, p-value rounding, and output
formatting.

```bash
cargo build --release --locked --manifest-path subcoli_rs/Cargo.toml
oggi subcoli \
  --manifest processed/assembly_manifest.tsv \
  --id-table results/family/gene_to_assembly.tsv \
  --blast results/family_synteny.window.fa.blastp \
  --backend rust -o results/family_synteny_native
```

| Backend | Behavior |
| --- | --- |
| `auto` (default) | Use an available prebuilt library, otherwise Python |
| `python` | Force the reference DP kernel |
| `rust` | Require a compatible prebuilt library; fail early if unavailable |

Discovery checks an explicit `OGGI_SUBCOLI_LIB` filename, the directory containing
`oggi/synteny/blocks.py`, the package parent (the old library location), then
`subcoli_rs/target/release` under that parent. Library names are
`liboggi_subcoli.so`, `liboggi_subcoli.dylib`, or `oggi_subcoli.dll`.
An invalid explicit override fails even in auto mode. Builds are specific to
the OS and architecture, and the C ABI is versioned.

Subcoli never downloads or compiles a library during a run. Its Rust DP is
single-threaded; `--threads` controls DIAMOND. The Windows package ships the native library. The Unix Python package
provides the Python backend, and `subcoli_rs` is not included as a workspace
in the Python package configuration. This acceleration is available from a
source checkout or an explicitly supplied compatible library.

<details>
<summary>Native compatibility and validation</summary>

Both directions preserve point visitation order, immutable predecessor paths,
shared rectangle reuse counts, strict coverage comparisons, exclusive gap
boundaries, score ties, p-value filtering, and block order. Python inputs are not
mutated and returned block frames retain their indices. Path export still scales
with the total lengths of paths; this kernel is designed for local windows.

```bash
cargo test --locked --manifest-path subcoli_rs/Cargo.toml
python -m unittest discover -s tests -p 'test_subcoli_rust.py' -v
python -m unittest discover -s tests -p 'test_pipeline_regressions.py' -v
```

Native differential tests skip without a built library. They cover ties,
unsorted anchors, overlapping/duplicate coordinates, fractional penalties,
gap limits, both orientations, and varied cutoffs.

</details>

## BUSCO and species-tree construction

### Run BUSCO

```bash
# Proteins from reduce, preserving assembly names.
oggi busco --manifest processed/assembly_manifest.tsv \
  -m proteins -l viridiplantae_odb12.2 -t 32 -o results/busco

# Alternatively, run a directory of genome FASTAs.
oggi busco -i genomes/ -m genome -l viridiplantae_odb12.2 \
  -t 32 -o results/busco_genomes
```

Supply exactly one of `-i/--input` and `--manifest`. `-i` accepts one FASTA or
a directory's immediate FASTA files. Supported uncompressed suffixes are
`.fa/.faa/.fasta/.fas/.pep/.fna`, case-insensitive. Modes are `proteins`
(default), `genome`, and `transcriptome`; choose the mode matching the sequences.

Assembly names come from filename stems or the manifest's `assembly` column.
BUSCO/tree assembly IDs must start with a letter, digit, or underscore and
contain only letters, digits, underscores, dots, and hyphens. Duplicate IDs,
repeated input files, and reserved output names `_oggi_busco`,
`busco_manifest.tsv`, and `busco_run_summary.json` are rejected.

All runs use an explicit common versioned lineage. A local dataset directory
must have that dataset basename; unversioned names and `run_` prefixes are not
accepted by `oggi busco`.

```bash
oggi busco -i proteomes/ \
  -l /data/busco_downloads/lineages/viridiplantae_odb12.2 \
  --download-path /data/busco_downloads --offline \
  -t 32 -o results/busco_offline
```

`--backend auto` uses [PyHMMER](https://doi.org/10.1093/bioinformatics/btad214)
for protein inputs when the BUSCO executable belongs to the current Python
environment with BUSCO 6.1.0 and PyHMMER 0.12.3. The adapter loads each
proteome once, searches all marker HMMs in memory, then passes domain tables
to BUSCO for classification and FASTA export. It runs in a separate Python
process and leaves the BUSCO installation unchanged. The adapter uses an
internal BUSCO interface, so other versions, external executables, genome
and transcriptome inputs keep the original sequential workflow.
Use `--backend busco` to force the original executable or `--backend pyhmmer`
to require acceleration. The latter reports incompatible installations
before launching a batch. For pip installations, `pip install '.[busco]'`
adds PyHMMER to an environment that already has BUSCO and its dependencies.

`--threads` is the total CPU budget (default 8). Following
[Phyling](https://doi.org/10.1093/g3journal/jkag062), accelerated batches
use up to one concurrent assembly per four CPUs from eight CPUs onward.
The budget is divided evenly among workers. A single sample uses all CPUs.
Each worker holds one proteome in memory. Limit concurrent assemblies with
`--jobs`, or use `--jobs 1` to run PyHMMER on one sample at a time.
The default shared download cache is
`OUTPUT/_oggi_busco/downloads`. For a named lineage in an online parallel
batch, the first sample runs alone to populate the cache. Remaining samples
use it offline. Pass `--offline` with cached data to start in parallel.
The run summary records the backend, workers and threads per worker.
`--busco /path/to/busco` selects an executable.

```text
results/busco/
├── sample_A/run_viridiplantae_odb12.2/
│   ├── full_table.tsv
│   ├── short_summary.json
│   └── busco_sequences/single_copy_busco_sequences/*.faa
├── sample_B/...
├── busco_manifest.tsv
├── busco_run_summary.json
└── _oggi_busco/
    ├── logs/*.busco.log
    └── downloads/
```

The manifest contains `assembly` and absolute `busco_dir` columns and is
published only after every BUSCO run succeeds. The batch output must be new or
empty; individual assembly output directories must be new. There is no automatic
`--force` or `--restart`. Nonzero exits or missing expected outputs stop the batch
and retain logs and completed results; rerun into a new directory after repair.
A valid BUSCO run can have zero single-copy hits.

### Organize existing BUSCO results

To skip rerunning BUSCO, point `--busco-dir` at the common parent containing one
subdirectory per assembly:

```text
busco/
├── sample_A/run_viridiplantae_odb12.2/busco_sequences/single_copy_busco_sequences/
├── sample_B/run_viridiplantae_odb12.2/busco_sequences/single_copy_busco_sequences/
├── sample_C/run_viridiplantae_odb12.2/busco_sequences/single_copy_busco_sequences/
└── sample_D/run_viridiplantae_odb12.2/busco_sequences/single_copy_busco_sequences/
```

```bash
oggi species-tree --busco-dir /path/to/busco \
  --lineage viridiplantae_odb12.2 \
  --threads 32 --jobs 8 -o results/species_tree_existing
```

Only immediate assembly directories are discovered. Directories without `run_*`
are reported as ignored. All selected `run_*` names must match; ensure that they
also contain results from the same actual dataset. Multiple runs per assembly
require `--lineage`. Only single-copy `.faa` files are collected; duplicated and
fragmented hits are excluded.

To select or rename samples explicitly, use a TAB-separated manifest:

```text
assembly	busco_dir
sample_A	/path/to/busco/sample01
sample_B	/path/to/busco/sample02
sample_C	/path/to/busco/sample03
sample_D	/path/to/busco/sample04
```

`busco_dir` may point at an assembly output or its `run_*` directory. Relative
paths resolve from the manifest directory. Missing paths, duplicate assemblies,
or reuse of the same run are errors. The reduce manifest cannot be passed
directly to `species-tree` because it lacks `busco_dir`.

### Per-marker gene trees and ASTRAL-IV

The default workflow groups single-copy BUSCO sequences by marker, rewrites
headers to assembly IDs, aligns and trims each marker, and builds one IQ-TREE
gene tree per marker. [ASTRAL-IV](https://github.com/chaoszhang/ASTER) summarizes
the unrooted gene trees into a species or assembly tree. Install the
[`aster` package](https://bioconda.github.io/recipes/aster/README.html) for its
`astral4` executable if you manage the external tools separately.

| Option | Default and meaning |
| --- | --- |
| `--sequence-type` | `protein`; use `cds` to build nucleotide trees from protein-guided CDS alignments |
| `--min-occupancy` | `1.0`; minimum fraction of assemblies with a single-copy sequence |
| `--threads` / `--jobs` | `8` total threads and at most `4` concurrent alignment or gene-tree jobs |
| `--trim` | `gap` runs trimAl `-gt 0.1`; also accepts `automated1` or `none` |
| `--model` | `MFP` selects a model for each gene tree; use a fixed IQ-TREE model to skip model selection |
| `--bootstrap` / `--alrt` | `0` / `0`; enabled values must be at least `1000` |
| `--seed` | `42` for tree inference |
| `--outgroup` | Optional comma-separated assembly IDs used to root the final species tree |
| `--stop-after` | `tree`; use `extract`, `align`, or `gene-trees` to stop before the species-tree summary |
| `--mafft` / `--trimal` / `--iqtree` / `--astral` | Explicit executable paths or names |

IQ-TREE discovery tries `iqtree3`, `iqtree2`, then `iqtree`. The summary stage
looks for ASTER's `astral4`. Each gene tree needs data for at least four
assemblies. Each input assembly must occur in at least one gene tree for
ASTRAL-IV to run. Lower `--min-occupancy` to allow missing markers.

```bash
# Protein gene trees with at least 90% marker occupancy.
oggi species-tree --manifest results/busco/busco_manifest.tsv \
  --min-occupancy 0.9 --threads 32 --jobs 8 -o results/species_tree_protein

# Nucleotide gene trees from the same per-marker protein alignment and trim columns.
oggi species-tree --manifest results/busco/busco_with_cds.tsv \
  --sequence-type cds --min-occupancy 0.9 \
  --threads 32 --jobs 8 -o results/species_tree_cds
```

CDS mode uses the `.fna` matching each selected BUSCO `.faa`. For protein-only
BUSCO runs, add a `cds_fasta` column to the manifest with the corresponding
CDS FASTA for each assembly. Plain and gzip-compressed FASTA files are
supported. The first field of each CDS FASTA header must match the original
BUSCO protein ID. Paths resolve relative to the manifest. oggi checks frame and
translation under the standard genetic code before aligning proteins, then
projects sequence gaps and trim columns to whole codons. IQ-TREE analyzes
the resulting nucleotide alignments as DNA.

### FastTree and CUDA acceleration

`oggi species-tree --tree-method fasttree` runs ordinary FastTree (discovery:
`FastTree`, `fasttree`, `FastTreeMP`). `--tree-method fasttree_gpu` runs
[fasttree_gpu](external/fasttree_gpu). Build it from the
optional sources before running oggi. If you cloned without submodules, first
run `git submodule update --init -- external/fasttree_gpu`.

```bash
cd external/fasttree_gpu
make cuda CUDA_ARCH=sm_86  # Choose the architecture for your NVIDIA GPU.
make install PREFIX="$HOME/.local"
export PATH="$HOME/.local/bin:$PATH"
```

Use `make cpu` and `make install DEFAULT_BACKEND=cpu PREFIX="$HOME/.local"`
for a CPU-only installation. `--fasttree` accepts an explicit executable path.

```bash
oggi species-tree --manifest results/busco/busco_manifest.tsv \
  --tree-method fasttree_gpu --fasttree-backend auto --gpu-device 0 \
  --fasttree-model LG --threads 32 --jobs 8 -o results/species_tree_gpu
```

The default strategy runs FastTree for each marker and writes the final species
tree to `results/species_tree_gpu/05_astral/species_tree.treefile`.
`--fasttree-model` selects `LG` (default), `JTT` or `WAG` for proteins.
CDS alignments use FastTree's nucleotide GTR model. `--fasttree-support` sets
SH-like local support resamples (default 1000; 0 disables), and
`--fasttree-gamma` enables Gamma20 branch-length rescaling.

`--fasttree-backend auto` permits CPU fallback; `cpu` forces the CPU numerical
path and `cuda` requires a usable NVIDIA device. CUDA still uses CPU paths for
unsupported or small operations. GPU FastTree gene-tree jobs may compete for
device memory. Use `--jobs` to bound concurrency.
See docs/GPU_OPTIONS.md in the [FastTree GPU submodule](external/fasttree_gpu).

The [MUSCLE GPU](external/muscle_gpu) submodule provides
the separate protein alignment tool. Follow its build instructions under
`external/muscle_gpu` to use it directly. oggi's species-tree alignment step
currently invokes MAFFT.

### Outputs and optional concatenation

Each source marker must contain exactly one sequence per assembly. Terminal
protein stops are removed; internal `*` and `U/O/J/?` become `X`.
The sequence map records original IDs and conversions. The occupancy report
records marker selection. Gene-tree inputs are checked for matching taxon IDs.
Each assembly becomes one tree tip. Without an outgroup, the tree is
interpreted as unrooted.

```text
results/species_tree/
├── assemblies.tsv
├── marker_occupancy.tsv
├── selected_buscos.txt
├── sequence_map.tsv
├── cds_map.tsv                     # CDS mode
├── 01_loci/                        # Per-marker protein and optional CDS FASTA
├── 02_alignments/                  # MAFFT and optional codon alignments
├── 03_trimmed/                     # Trimmed alignments and CDS column maps
├── 04_gene_trees/
│   ├── *.treefile
│   ├── gene_trees.nwk              # One Newick tree per retained marker
│   └── gene_trees.tsv
├── 05_astral/species_tree.treefile
├── logs/
└── run_summary.json
```

Use a new or empty output directory. Failed runs retain their logs and
intermediates. `--stop-after gene-trees` keeps the Newick bundle and requires
no ASTRAL-IV executable.

`--strategy concat` runs the previous concatenated-protein workflow. It
writes the supermatrix and NEXUS partitions under `04_supermatrix/` and
the final tree to `05_iqtree/species_tree.treefile` or
`05_fasttree/species_tree.treefile`. IQ-TREE uses partitioned inference and
defaults to 1000 UFBoot and 1000 SH-aLRT replicates in this mode. Use
`--stop-after concat` to write the supermatrix and partitions only.

## Clustering methods

`cluster` always receives one target-family protein FASTA and an explicit
gene-to-assembly map. Every successful candidate assigns every target exactly
once. Unsupported genes remain unresolved singletons. `--target hog` is the
default; `--target locus` declares a different comparison target but does not
turn sequence clusters into proven corresponding loci.

| `-M` method | Construction input and behavior |
| --- | --- |
| `auto` | Run applicable candidates, score them on a fixed shared scope, report selection or ambiguity |
| `mmseqs` | MMseqs `easy-cluster` on family proteins |
| `cdhit` | CD-HIT on family proteins |
| `similarity-mcl` | MCL on symmetric sequence-similarity edges |
| `weighted-mcl` | MCL with additional synteny, species-tree, or construction-constraint factors |
| `weighted-louvain` | NetworkX Louvain on the same weighted graph construction |
| `tree` | Complete linkage on family gene-tree path distances |
| `hog-tree` | Bundled OrthoFinder family-tree rooting/reconciliation/HOG inference |
| `orthofinder` | Project whole-proteome HOGs onto target genes |
| `orthofinder-mmseqs` | Subdivide each imported HOG independently with MMseqs |
| `orthofinder-cdhit` | Subdivide each imported HOG independently with CD-HIT |

`gephi` aliases `weighted-louvain`. Legacy `mcl` resolves to `weighted-mcl`
when tree/synteny/constraints are supplied, otherwise `similarity-mcl`.
`weighted-mcl` is skipped without additional construction evidence because it
would duplicate similarity-MCL. Louvain can run on base sequence weights alone.

### Sequence and graph methods

```bash
oggi cluster -i family.fa --gene-map gene_map.tsv \
  -M mmseqs -c 0.8 --coverage 0.8 -o runs/mmseqs

oggi cluster -i family.fa --gene-map gene_map.tsv \
  -M similarity-mcl --similarity family.blastp \
  -c 0.5 --coverage 0.8 -I 1.5 -o runs/similarity_mcl

oggi cluster -i family.fa --gene-map gene_map.tsv \
  -M gephi --similarity family.blastp --collinear-pairs synteny.tsv \
  --louvain-resolution 1.0 --gene-tree family.treefile \
  -o runs/weighted_louvain
```

MMseqs uses `--alignment-mode 3 --seq-id-mode 0` and bidirectional
`--cov-mode 0`. CD-HIT uses alignment-length identity (`-G 0`), coverage on both
sequences (`-aL/-aS`), and `-g 1 -d 0`; identity must be at least 0.4.
Short proteins excluded by CD-HIT remain unresolved singletons.

MCL base weights are the symmetric best-HSP identity multiplied by minimum
query/subject coverage, with inclusive coordinates. The best HSP is selected
before applying identity/coverage thresholds; HSPs are not summed. Weighted
construction multiplies existing edges by observed synteny support (default
boost 2), an optional assembly-tree distance prior (0.6–1; same assembly 1), and
explicit soft constraints. Unknown synteny is neutral. MCL self-loops preserve
isolates; artificial loops are omitted from Louvain.

Louvain is a NetworkX implementation, not a Gephi Java invocation. Its positive
resolution gamma defaults to 1; larger values favor smaller communities.
Use the canonical `weighted-louvain` name and `resolution` in JSON grids.
The run records a fixed seed, NetworkX version, graph checksums, and construction
modularity. This construction objective is separate from the shared evaluation
graph and auto score. Graph communities alone do not establish orthology.

The Gephi convention discussed in the previous guide uses the reciprocal
resolution (`Gephi r = 1/gamma`); equivalent objectives do not guarantee the
same heuristic result. Louvain runs in a budgeted subprocess, retains isolates
as unresolved singletons, and exports `graph.abc`, `nodes.json`, and `louvain.json`
in its worker directory. A graph without edges returns singleton groups with
undefined construction modularity.

Graph methods can build a target-only MMseqs search when `--similarity` is
omitted. In auto mode, invalid supplied similarity is recorded in
`manifest.json:similarity_recovery` and triggers an attempted target-only rebuild.
If MMseqs is missing or rebuilding fails, affected methods fail explicitly.
Single-method runs reject invalid supplied similarity.

### Gene-tree distance clustering

```bash
oggi cluster -i family.fa --gene-map gene_map.tsv \
  -M tree --gene-tree family.treefile --tree-threshold 0.1 -o runs/tree

oggi cluster -i family.fa --gene-map gene_map.tsv \
  -M auto --gene-tree family.treefile --ranking-metric silhouette \
  -o runs/auto_gene_tree
```

The tree adapter sums branch lengths between leaves and applies SciPy complete
linkage. Cutting at `--tree-threshold` bounds every within-cluster pair distance.
The default 0.1 is in the input tree's units, not sequence identity or a universal
biological threshold. Rooting is unnecessary; internal supports do not enter
distances. Finite nonnegative lengths are required on all non-root edges.
Polytomies, zero edges, quoted labels, and comments are accepted.

Extra tree leaves do not enter clustering. Tree-missing target genes remain
unresolved singletons. The evaluation scope is the fixed target/tree
intersection unless explicit evaluation distances/alignment take precedence.
This method does not infer duplications or enforce strict monophyly.

To compare thresholds, save a JSON config and pass `--config tree_grid.json`:

```json
{
  "ranking_metric": "silhouette",
  "grid": {
    "tree": [
      {"threshold": 0.025}, {"threshold": 0.05}, {"threshold": 0.1},
      {"threshold": 0.2}, {"threshold": 0.4}
    ]
  }
}
```

Report parameter search ranges and candidate counts when comparing methods.

## Family HOG inference

`cluster -M hog-tree` treats the supplied family as one OG and uses bundled
OrthoFinder algorithms for gene-tree rooting, reconciliation, duplication
marking, and recursive HOG assignment. It needs no installed OrthoFinder
executable or complete proteomes.

Required inputs are the exact family FASTA/map, a family gene tree containing
exactly those gene IDs, a species tree covering the mapped assemblies, and an
explicit outgroup. Extra species without family genes are allowed. Species-tree
branch lengths are optional for this method; family-tree non-root lengths must
be finite and nonnegative. FastTree numeric supports and IQ-TREE composite
labels such as `99.8/100` are accepted as metadata.

```bash
oggi cluster -M hog-tree --target hog \
  -i results/family/gene_family.fa \
  --gene-map results/family/gene_to_assembly.tsv \
  --gene-tree /path/to/family.treefile \
  --species-tree results/species_tree/05_astral/species_tree.treefile \
  --outgroup OUTGROUP_ASSEMBLY_ID --hog-level N1 \
  -o results/family_hogs
```

Replace `OUTGROUP_ASSEMBLY_ID` with actual tree-tip IDs (comma-separated for
multiple outgroups). The outgroup is mandatory even for already rooted inputs.
It must correspond exactly to one side of a species-tree edge; complementary
splits in arbitrarily rooted inputs are accepted. Unknown, repeated, empty,
non-monophyletic, or all-species outgroups fail.

The adapter roots the species tree and generates deterministic node names:
`N0` is the root including outgroups; `N1` is the ingroup root when at least
two ingroup species exist. Further nodes follow ingroup-first preorder.
Inspect `species_node_map.tsv` rather than reusing labels from an unrelated
OrthoFinder run. Input support labels are not HOG node IDs.

The family gene tree is rooted by OrthoFinder's `GetRoot` using species topology.
Outgroup genes need not be one gene-tree clade. If the family has no outgroup
gene, the first informative represented species split is used and the absence
is recorded. Rooted gene trees must be bifurcating; an unrooted binary tree's
three-way root is accepted, but unresolved internal polytomies fail explicitly.

All hierarchy levels are exported, while `--hog-level` selects one flat
candidate. For species tree `(O,(A,B))` and family tree
`(o,((a1,b1),(a2,b2)))`, the family can remain one HOG at N0 but split into
`{a1,b1}` and `{a2,b2}` at N1. The outgroup gene remains an unresolved singleton
in the N1 flat partition. Optional `--split-paralogous-clades` enables the extra
upstream `-y` splitting behavior. Do not concatenate different HOG levels.

Artifacts are under `candidates/hog-tree-*/hogs/RUN_ID/`:

| Output | Purpose |
| --- | --- |
| `SpeciesTree_rooted_node_labels.txt` | Rooted tree with generated HOG levels |
| `GeneTree_rooted.nwk` / `GeneTree_reconciled.nwk` | Rooted and reconciled family trees |
| `species_node_map.tsv` / `gene_id_map.tsv` | Descendant scopes and restored biological IDs |
| `input_species_node_labels.tsv` / `input_gene_node_labels.tsv` | Original labels and descendant sets |
| `gene_events.tsv` / `duplications.tsv` | Final event annotations / earlier reconciliation duplication records |
| `hog_members.tsv` / `unresolved_genes.tsv` | HOG memberships and unresolved targets |
| `inference.json` | Parameters, provenance, counts |
| `Phylogenetic_Hierarchical_Orthogroups/N*.tsv` | Separate wide tables for every level |

Wide HOG tables retain `HOG`, `OG`, `Gene Tree Parent Clade`, and species columns.
The family is internally `OG0000000`; biological outputs restore original IDs.
Supports are not transferred onto changed splits after reconciliation.
`manifest.json:family_hog_runs` records artifact paths.

Auto considers `hog-tree` only with both trees, an outgroup, and `--target hog`.
Other species-tree methods should receive an already rooted tree, such as this
adapter's exported tree. HOG workers obey time limits; resume validates completed
artifacts by SHA-256 and uses new attempt directories after interruptions.
Raw HOGs and candidate clusters remain available when internal scores cannot
recommend a result. Source provenance and adaptations are documented in
[orthofinder_hog/README.md](orthofinder_hog/README.md).

## Whole-proteome OrthoFinder and HOG import

### Run or convert with the standalone wrapper

```bash
oggi orthofinder -i proteomes/ -o results/orthofinder \
  -t 16 -a 8 -I 1.2 -M msa -S diamond -A famsa -T fasttree --level N0

# For an existing completed run, no OrthoFinder inference is launched.
oggi orthofinder --results-dir /path/to/Results_run --list-levels
oggi orthofinder --results-dir /path/to/Results_run \
  --level all --parsed-output results/parsed_hogs
```

To use the CUDA version for OrthoFinder gene trees:

```bash
oggi orthofinder -i proteomes/ -o results/orthofinder_gpu \
  -M msa -A famsa -T fasttree_gpu --fasttree-backend auto --gpu-device 0
```

This requires OrthoFinder 3 with `--config` support (tested with 3.1.5).
oggi writes `results/orthofinder_gpu.fasttree_gpu.json`, registers the
`fasttree_gpu` tree method with an absolute executable path and passes it via
`--config`. Existing installations and user configuration are preserved.
`--fasttree /path/to/fasttree_gpu` selects an explicit executable.
OrthoFinder controls concurrent gene-tree jobs with `-a`; reduce this value if
multiple jobs compete for GPU memory. Ordinary `-T fasttree` retains its existing
behavior. The GPU method requires `-M msa`.

For `oggi cluster` methods that infer complete-proteome HOGs (`orthofinder` and
its hybrids), add `--orthofinder-tree-method fasttree_gpu`; `--fasttree`,
`--fasttree-backend` and `--gpu-device` also apply. The generated configuration
is retained under the run's `work/orthofinder` directory.
Existing `--orthofinder-results` are imported without rerunning tree inference.

Each input FASTA is one complete proteome. `-o` must be nonexistent; do not
create it first. When omitted, a unique sibling directory is chosen. Default
inference uses MSA/FAMSA/FastTree, DIAMOND, and MCL inflation 1.2. The wrapper
runs the full analysis rather than requesting an obsolete early stop.
`-s/--species-tree` supplies a rooted species tree; `-y/--split-hogs` enables
the additional upstream split behavior.

`--results-dir` converts existing results without rerunning inference. If the
parent contains multiple runs, provide the exact result directory.
`--level N0` is the default; another `N<number>` selects that node.
`--level all` converts each available node separately, excluding already
converted tables. A missing N0 is an error, never a substitution with N1.
Named node files take precedence. For OrthoFinder 3.2 results without a named
root file, oggi reads the final `WorkingDirectory/N0.ids.tsv` and resolves its
gene IDs using `SequenceIDs.txt` and `SpeciesIDs.txt` from the same directory.
Each name must occur in the matching species and parent OG in
`Orthogroups/Orthogroups.tsv`. Missing or ambiguous mappings stop conversion.
Only the final root table defines membership in this mode. Unassigned genes
remain unassigned. The first-pass `N0_mcl.ids.tsv` is never used.

`--level OG` reads the published orthogroup table directly.

Each HOG level yields `N1.long.tsv` with `gene_ID/ogg_cluster/assembly_ID` and
`N1.metadata.long.tsv` adding `Orthogroup`, `Gene Tree Parent Clade`, and
`HOG_level`. IDs remain strings; empty cells produce no rows; duplicate membership
within one assembly at one level is rejected. Without `--parsed-output`, converted
files are written beside the source HOG tables and replaced on repeated parsing.
Original tables remain intact.

### Reuse HOGs in target-family clustering

```bash
oggi cluster -M auto -i family.fa --gene-map gene_map.tsv \
  --orthofinder-results /path/to/Results_run --hog-level N1 \
  --gene-tree family.treefile --collinear-pairs synteny.tsv \
  -o runs/imported_hogs
```

Normally a result needs `Log.txt` with completion evidence. A downloaded HOG
export can be accepted with `--orthofinder-export` if it also contains the labelled
species tree. An absent log is then recorded as unverified completion; an existing
incomplete log is still rejected. Ambiguous result directories and explicit node
choices are not silently replaced.

Exact assembly names take priority. Otherwise target-gene memberships must
identify a unique, one-to-one source-column alias. The importer does not strip
suffixes or guess from gene prefixes. Original maps and labels remain unchanged.
Unresolvable assemblies or genes absent from the selected scope remain unresolved
singletons. Zero imported targets fail the affected candidates; nonzero partial
imports are explicitly marked `partial`.

When a labelled species tree exists, the selected node must occur exactly once
and contain all nonempty assignments. Empty outgroup columns are valid.
Without that tree, scope is recorded as unverified. In imported results, N1
must not be assumed to mean the ingroup from its number alone.

Import diagnostics include `orthofinder_import.json`,
`orthofinder_assembly_mapping.tsv`, and `orthofinder_assignments.tsv` with original
HOG/OG/clade membership and missing reasons. Hybrid final labels are in each
candidate's `clusters.tsv`. Import coverage and evaluation coverage are separate.

### Launch whole-proteome candidates from cluster

```bash
oggi cluster -M auto -i family.fa --gene-map gene_map.tsv \
  --proteomes proteomes/ --hog-level N0 --target hog \
  -t 16 -o runs/full_proteomes_auto
```

`--proteomes` explicitly declares completeness. Filename stems must exactly
match mapped assembly IDs, and target IDs/sequences must occur in their mapped
proteomes. A full run is shared by the HOG and hybrid candidates. Without
`--proteomes` or `--orthofinder-results`, those whole-proteome methods are skipped;
a target-family FASTA is never passed off as a whole proteome.

Hybrids subdivide each HOG independently and cannot merge across HOGs. Default
`--hybrid-threads 1` is capped by `-t`, and `--hybrid-timeout 300` limits each
within-HOG subprocess. MMseqs child processes receive the matching
`MMSEQS_NUM_THREADS` without altering the parent environment. Candidate/global
budgets also apply.

Progress includes HOG index, source ID, gene count, threads, elapsed time, and
`hybrid_progress.json`. Validated atomic `hog_checkpoints/` permit an unchanged
`--resume` to reuse completed HOGs. Interrupted work runs in a new directory;
a partial refinement is never scored as complete.

## Evaluation and metric reports

### Shared inputs and scope

In auto mode, evaluation inputs are prepared once before inspecting candidate
labels. All six metrics use the same fixed gene set. Source priority is:

1. Explicit `--evaluation-distances` or `--evaluation-alignment`.
2. A supplied `--gene-tree`, using the target/tree intersection.
3. Explicit `--evaluation-features` with Euclidean distances.
4. Otherwise, protein dipeptide composition: Hellinger distances from 400
   canonical dipeptide frequencies.

A malformed explicitly supplied source is reported and never replaced with the
composition fallback. Composition is not phylogenetic evidence. Noncanonical
residues break dipeptide pairs without modifying the source FASTA.

With no explicit features, DB/CH/DBCV use positive-eigenvalue classical PCoA of
the shared distances. `auto_feature_dimensions=32` retains boundary ties, so the
actual dimension may exceed 32. Metadata reports scaling, retained/negative
inertia, and reconstruction stress. These scores describe the Euclidean
projection, not necessarily the original distances exactly.

With no explicit evaluation graph, modularity uses a symmetric union kNN graph:
`auto_graph_neighbors=15`, reduced to `n-1` when needed, boundary ties included,
weight `exp(-distance/median_positive_distance)`, resolution 1.
Candidate construction graphs are not reused as evaluation graphs.

The composition fallback uses a deterministic SHA-256 seed/ID sample above
`max_distance_genes=2000` and excludes sampled proteins without canonical
dipeptides. Explicit distance/tree/feature sources retain their budget checks;
they are not silently sampled. Scope, exclusions, and coverage are exported.

### Six separate metrics

| Metric | Raw direction | Display score, 0–100 |
| --- | --- | --- |
| Silhouette | Higher, [-1,1] | `50*(s+1)` |
| Dunn | Higher, nonnegative | `100*d/(1+d)` |
| Modularity | Higher, fixed undirected graph, gamma=1 | `50*(q+1)` |
| Davies–Bouldin | Lower, nonnegative | `100/(1+db)` |
| Calinski–Harabasz | Higher, nonnegative | `100*ch/(1+ch)` |
| DBCV | Higher, [-1,1] | `50*(v+1)` |

These are fixed display conversions, not calibrated accuracy percentages.
Equal numbers across metrics have different meanings. No run-specific min-max
normalization or six-metric composite is used. Formulas are also exported in
`score_formulas.json`.

Silhouette compares mean within-cluster distance with the nearest alternative
cluster's mean distance. Singletons contribute zero. Dunn is minimum
between-cluster distance divided by maximum within-cluster diameter.
For ranking, both require `2 <= k <= n-1` on the common scope. One-cluster and
all-singleton results remain available but are unrankable.

For zero diameter and positive separation, `scores.tsv:dunn_index` is `NA` with
`dunn_status=unbounded_positive_separation` and `dunn_bounded=1`. The separate
metric exports and `dunn_raw` represent this as `Infinity` with display score
100. Undefined 0/0 remains `NA`. Other undefined metrics carry a reason rather
than a fabricated zero. DBCV conservatively requires at least three genes per
group and no duplicate feature vectors; degenerate centroids/scatter and
numerical failures are reported as undefined.

### Selection

Default ranking uses `50*(mean_silhouette+1)`. Explicit
`--ranking-metric dunn` uses bounded Dunn instead. Legacy B/R/A/Q geometric
weights no longer determine ranking. Constraints and pairwise ARI are separate
diagnostics.

| `selection.json` status | Meaning |
| --- | --- |
| `selected` | One best eligible partition |
| `equivalent_best` | Multiple best candidates have identical full membership; export their common partition |
| `ambiguous` | Distinct full partitions tie within `tie_tolerance`; selected TSV is header-only |
| `not_evaluable` | Successful partitions exist but none can be ranked; selected TSV is header-only |
| `failed` | All methods failed/skipped; CLI exits 2 |

Agreement on the evaluation subset does not make different full partitions
equivalent. `representative_clusters.tsv` is an inspection copy when no unique
recommendation is made. Exit 0 means a report was generated, not biological
validation.

Coverage is separate from quality: `evaluation_coverage` is fixed evaluable
genes/input genes, `assignment_coverage` is targets not marked unresolved/input
genes, and `singleton_gene_fraction` describes the evaluation set.
`min_evaluation_coverage` defaults to 0; a prespecified positive threshold can
block recommendation while preserving computed scores.

Scoring against a construction gene tree measures internal fit and may favor
tree-based candidates. Report raw metrics, distance definitions, coverage,
group counts, singleton/unresolved fractions, and parameter search ranges.
These scores do not independently validate HOGs, locus correspondence, or
duplication events.

### Optional evaluation inputs

| Option | Contract |
| --- | --- |
| `--evaluation-alignment` | Trusted aligned protein FASTA with exactly the target IDs |
| `--evaluation-distances` | TSV `gene_a/gene_b/distance`; complete pairwise target distances in [0,1], symmetric with zero diagonal; requires `--distance-provenance` |
| `--evaluation-features` | Header `gene_ID` then finite numeric feature columns; each target exactly once; used without automatic scaling |
| `--evaluation-graph` | TSV `gene_a/gene_b/weight`; undirected nonnegative edges, no duplicates/self-edges/non-target IDs; missing targets remain isolates |

Never turn absent search hits into distance 1. Explain the source, alignment,
identity denominator, coverage, and gap treatment for external distances.
For a supplied alignment, ungapped residues must match the target FASTA.
Pairwise p-distances use canonical residue pairs, excluding gaps and ambiguity;
paired coverage must reach `min_pair_coverage` on both ungapped sequences.
An incomplete matrix makes shared distance scores unavailable for all candidates.
Gene-tree path distances may exceed 1 and are not converted to `1-distance`
sequence similarities. Outside auto, the extra feature/graph metrics need their
explicit inputs; their full-target scope may differ from partial tree scope.

## Constraints and evidence

```text
gene_a	gene_b	relation	weight	source	block_id	role	target
a	b	same	1	curated_A	event_1	evaluation	locus
a	c	different	1	curated_B	event_2	evaluation	locus
```

`relation` is `same/different`, `role` is `construction/evaluation`, and weights
must be positive finite values. The declared `target` must match the run; use
`--constraints-target` when it is absent from the file. Locus constraints refer
to corresponding loci, while HOG constraints refer to the selected ancestral
node. Unknown relations never become negative constraints.

Construction constraints are resolved before the evaluation labels are examined.
Within each role, a different-edge inside a same-connected component quarantines
the constraints touching that component in `conflicts.tsv`. Duplicate rows are excluded.
Evaluation rows sharing a construction source, block, or pair are excluded;
`--construction-source` can additionally name evidence producers used by graph,
tree, or synteny inputs. Block IDs must identify events globally across sources.
The program cannot discover undisclosed shared evidence.

Construction constraints softly modify existing edges: `same` multiplies by
`2^weight` and `different` by `0.5^weight`, with weight capped at 4. They do not
force hard must-links/cannot-links or add window-neighbor genes to the output.

```bash
oggi cluster -i family.fa --gene-map gene_map.tsv -M auto \
  --target locus --constraints constraints.tsv --constraints-target locus \
  --evaluation-alignment trusted_family_alignment.fa \
  --collinear-pairs construction_pairs.tsv --construction-source discovery_synteny \
  -o runs/evaluated_auto
```

## Budgets, outputs, and resume

Use [cluster_auto.example.json](cluster_auto.example.json) for a bounded example
grid. Default configuration runs one parameter set per method. Custom grids
override candidate defaults, deduplicate identical parameters, and are visited
round-robin before further expansion. Missing evidence/dependencies do not
spend candidate slots; skip/failure reasons are recorded.

| Setting | Default |
| --- | ---: |
| `max_candidates` | 14 |
| `max_seconds` | 7200 |
| `candidate_timeout` | 1800 |
| `max_distance_genes` | 2000 |
| `min_pair_coverage` | 0.8 |
| `tie_tolerance` | 0.01 on the 0–100 scale |
| `min_evaluation_coverage` | 0.0 |
| `synteny_boost` | 2.0 |
| `seed` | 20260914 |
| `auto_feature_dimensions` / `auto_graph_neighbors` | 32 / 15 |

Time budgets bound external commands; `candidate_timeout` spans all external
commands for a candidate. They are not hard CPU/memory limits on all Python
work. Gene-tree distances and complete linkage need quadratic memory; increase
`max_distance_genes` only with an appropriate memory budget. Large whole-proteome
OrthoFinder runs may require larger explicit execution budgets.

Each `cluster -o` is a report directory:

| Output | Content |
| --- | --- |
| `SUMMARY.md` | Navigable report and successful candidate links |
| `selected_clusters.tsv` | Recommended full partition, or header-only when no recommendation |
| `selection.json` | Status, ranking metric, ties, scope, reasons |
| `scores.tsv` / `method_summary.tsv` | Scores, coverage, counts, parameters, per-method ranges |
| `metric_scores.tsv` / `metrics/*.tsv` | All six metric rows with sources and undefined reasons |
| `score_formulas.json` | Display conventions |
| `evaluation_genes.tsv` | Fixed scope and exclusions |
| `evaluation/` | Shared distances, features, graph, metadata/checksums in auto |
| `method_status.tsv` / `unsupported_genes.tsv` / `conflicts.tsv` | Failures, skips, unresolved targets, conflicting evidence |
| `manifest.json` | Inputs, commands, versions, hashes, inference/import provenance |
| `candidates/<id>/clusters.tsv` / `result.json` | Complete candidate partition and metadata |
| `candidates/<id>/cluster_statistics.tsv` | Evaluated sizes, within-group distances/diameters, coverage, silhouette |
| `candidates/<id>/silhouette.tsv` / `diagnostics.svg` | Per-gene scores and size/distance/score distributions |
| `work/<attempt>/` | Tool work directories and logs |

Unified cluster tables use `gene_ID/assembly_ID/cluster_ID`. Numeric missing
values are `NA` in TSV and `null` in JSON. Read identifiers as strings:

```python
from oggi.clustering.data import read_tsv

scores = read_tsv(
    "runs/family_auto/scores.tsv",
    numeric_fields=["silhouette_mean", "dunn_index", "total_score"],
)
# For pandas: dtype=str, keep_default_na=False; decode only known numeric columns.
```

Resume the exact same command/output with `--resume`. Inputs, parameters, code,
and tool versions must match the recorded fingerprint. Completed candidate and
HOG checksums are validated; unfinished work uses a new attempt directory.
Changed fingerprints require a new output directory.

A lock prevents concurrent use of one report directory. Ctrl+C saves interruption
state and releases the lock; on POSIX, timed-out/interrupted external process
groups are terminated. After a hard kill, verify no process is alive before
removing a stale `.cluster.lock`. Inputs may not be inside the output directory.
Content hashes do not establish how precomputed evidence was generated, so
retain upstream commands and versions.

## Standalone wrappers

The wrappers keep their own CLIs and defaults, distinct from the unified
cluster adapters:

```bash
oggi cdhit -h
oggi mmseqs -h
oggi orthofinder -h
oggi wgdi -h
oggi mcscanx -h
```

MMseqs uses a private subdirectory under `--tmp`. Self searches exclude
equal query and target IDs unless `--keep-self` is set. Searches across
different FASTA files retain matching IDs. WGDI uses separate working folders for
each comparison and includes within-assembly pairs with `--include-self`.
MCScanX writes each comparison under `mcscanx_pairs/INDEX_INDEX/` so
assembly names with underscores cannot collide with other pairs or annotations.

| Wrapper | Capabilities and output |
| --- | --- |
| `cdhit` | CD-HIT clustering and converted `*.clstr.tsv`. Use `-U` for an absolute unmatched residue limit. The legacy `-u` caps unmatched fractions on both sequences. |
| `mmseqs` | `easy-cluster`, `easy-linclust`, `easy-search`; long table or m8 hits |
| `orthofinder` | Full inference or separate HOG/OG conversion |
| `wgdi` | BED/protein directories, DIAMOND, WGDI `-icl` collinearity |
| `mcscanx` | GFF/genome directories, preprocessing, DIAMOND, MCScanX |

Converted legacy clustering tables generally use
`gene_ID/ogg_cluster/assembly_ID`. Legacy CD-HIT/MMseqs parsers require complete
maps when `--assembly-map` is supplied; their no-map interfaces retain prefix
inference for compatibility. The unified `cluster` interface always requires
`--gene-map`.

## Python interfaces

The modules are importable after package installation or with the repository
on Python's import path.

<details>
<summary>Run one BUSCO assembly or a batch</summary>

```python
from oggi.phylogeny.busco import run_busco, run_busco_batch

single = run_busco(
    input_file="proteomes/sample_A.faa",
    output_dir="results/busco_single/sample_A",
    lineage="viridiplantae_odb12.2",
    mode="proteins",
    threads=16,
)
print(single["run_dir"])

batch = run_busco_batch(
    manifest="processed/assembly_manifest.tsv",
    output_dir="results/busco_batch",
    lineage="viridiplantae_odb12.2",
    threads=32,
)
print(batch["manifest"])
```

The single function's output is the exact new assembly directory; the batch
output is its shared parent. For a batch, choose exactly one of `input_path`
and `manifest`. Both accept `mode`, `threads`, `busco`, `backend`, `download_path`, and
`offline`. A single result includes `assembly/input_file/busco_dir/run_dir/command/log`;
a batch accepts an optional `jobs` cap and returns status, completed runs, and the manifest path.

</details>

<details>
<summary>Infer family HOGs directly</summary>

```python
from oggi.clustering.hog_tree import infer_hogs

result = infer_hogs(
    gene_tree="family.treefile",
    species_tree="species.treefile",
    gene_to_assembly={"a1": "A", "a2": "A", "b1": "B", "o": "O"},
    outgroup="O",
    output_dir="family_hogs",
    hog_level="N1",
    split_paralogous_clades=False,
)
print(result["groups"])
print(result["unsupported"])
```

`groups` contains every target once, including unresolved singletons.
`unsupported` identifies unresolved targets. The optional `check_budget` callback
checks stage boundaries; the CLI worker additionally enforces process timeouts.

</details>

## Troubleshooting and migration

### Upgrading from v3.0.0

Reinstall the 3.3.0 checkout and run `oggi --version` to verify the installed
version. To try the new terminal workbench, run `oggi agents --smoke` and
then `oggi agents` in your analysis directory.

### Upgrading from v2.0.0

The default `oggi species-tree` now needs ASTER's `astral4` executable and
writes `05_astral/species_tree.treefile` under the output directory. TrimAl
runs by default. Update scripts that consume the species tree to use the new
path, or pass `--strategy concat` to keep the previous concatenated workflow
and output paths. Use `conda env update -n oggi -f environment.yml` to update
an existing source environment.

### Upgrading from v1.0.0

- `reduce` now writes `<assembly>.gff`, `<assembly>.pep`, and `<assembly>.bed`
  without the old `_AGAT` suffix. Update scripts that construct these filenames,
  or read the paths from the generated `assembly_manifest.tsv`. Old
  `*_AGAT.*` outputs do not satisfy the current `--skip-existing` check; rerun
  preprocessing in a new output directory and use its new manifest.
- When an input protein ID occurs in multiple assemblies, `identify` and
  `subcoli` prepare copies with `assembly_` prefixes for every input gene.
  Use the newly generated family FASTA/map and regenerate downstream hits,
  trees, and collinearity inputs if their IDs changed. Globally unique IDs
  remain unchanged; original protein and BED files are preserved.
- Rust preprocessing is opt-in through `reduce --fast`. Subcoli defaults to
  `--backend auto`, uses a compatible prebuilt Rust library when available,
  and otherwise uses Python. See the build instructions above.
- Reinstall the updated checkout in your environment and check that
  `oggi --version` reports `oggi 3.3.0`.

### Common issues

| Symptom | Action |
| --- | --- |
| `oggi tree -h` fails | Use `oggi species-tree -h`; a short alias is not implemented |
| `oggi` is missing or Python imports fail | Activate the environment and install the checkout with `python -m pip install --no-deps -e .` |
| No shared single-copy BUSCOs | Inspect `marker_occupancy.tsv` and lineage consistency; consider a justified lower `--min-occupancy` |
| IQ-TREE stage rejects sample count | It requires four assemblies; use `--stop-after concat` for fewer |
| Tree tips do not match | Species tips use assembly IDs; gene-tree tips use exact protein IDs |
| Imported N0 missing | List available nodes and inspect the labelled tree; acquire actual N0 or explicitly select another scope |
| Selected clusters are header-only | Inspect `selection.json`; ambiguous/unrankable candidates remain under `candidates/` |
| Metric is `NA` | Inspect its reason and scope; singleton/degenerate partitions may make a metric undefined |
| Resume fingerprint differs | Use a new output directory after changes to code, input, settings, or tools |
| Rust subcoli unavailable | Build the shared library or use `--backend python`; no automatic build occurs |
| `reduce --fast` unavailable | Build/provide all three binaries or run the default AGAT engine |

Legacy `-M mcl -i hits --seq family.fa --gene-map map.tsv` remains accepted,
but `-o` is now a report directory. ABC-only fallback and guessed cluster
assembly names are removed. For intentional standalone ABC clustering use
`mcl edges.abc --abc -I 1.5 -o clusters.txt` directly.

When updating a server checkout, synchronize the package and support modules
together, including `oggi/clustering/` and `orthofinder_hog/`. Updating only an
old wrapper can leave mismatched implementations. Historical performance or
sample-specific import results are not validation of a new dataset.

## Development and documentation

Tests follow the installed dependencies and native build steps used by CI:

```bash
python -m pip install -e .
cargo test --locked --manifest-path subcoli_rs/Cargo.toml
cargo build --release --locked --manifest-path subcoli_rs/Cargo.toml
python -B -c "from oggi.synteny import blocks; assert blocks.resolve_backend('rust') == 'rust'"
python -B tests/run_tests.py
```

The strict runner fails on failures, skipped tests, or no discovered tests.
For the reduce Rust workspace, run `cargo test --locked --manifest-path reduce_rs/Cargo.toml`.
External-tool interface tests often simulate commands; they do not replace
real BUSCO/MAFFT/IQ-TREE or whole-proteome validation.

| Location | Role |
| --- | --- |
| `oggi/cli.py` | Command registry for the console and agent |
| `oggi/preprocessing/` / `oggi/inputs.py` | Representative isoforms, protein extraction, assembly manifests |
| `oggi/family/` | Gene ID normalization and target-family identification |
| `oggi/synteny/` | BED, window searches, collinear blocks, MCScanX and WGDI |
| `oggi/phylogeny/` | BUSCO execution and species-tree inference |
| `oggi/orthology/` | Whole-proteome OrthoFinder inference and conversion of existing results |
| `oggi/matrices/` | Sequence, assembly and synteny matrices, MCL helpers |
| `oggi/clustering/` | CD-HIT and MMseqs2 wrappers, target-family clustering, evaluation, reporting and resume |
| [desktop/macos/](desktop/macos/) | macOS packaging for the shared Electron GUI and Rust TUI |
| [oggi/agents/](oggi/agents/) | Terminal agent, model planner, local execution and Rust TUI |
| `orthofinder_hog/` | Bundled OrthoFinder/ETE algorithms, licenses and provenance |
| `reduce_rs/` / `subcoli_rs/` | Rust preprocessing tools and local synteny kernel |
| `legacy_imports/` | Former Python import names that forward to the current implementations |
| `pyproject.toml` / `conda-recipe/recipe.yaml` / `environment.yml` | Package, conda recipe, runtime environment |
| `tests/` / `.github/workflows/` | Regression suite and CI |

The installed `oggi` command, `python -m oggi` and the checkout launcher
`python oggi.py` share the same dispatcher. Existing installed Python imports
such as `from busco_process import run_busco` continue to resolve to the same
implementation. In a source checkout, install with `python -m pip install -e .`
to enable the old top-level import names.

The former BUSCO, species-tree, cluster/metric, family-HOG, HOG-import, and
subcoli guides have been merged into this README. Separate documents remain
only where they serve a distinct purpose:

- [Rust reduce compatibility](reduce_rs/README.md): detailed port semantics and historical benchmarks.
- [Bundled OrthoFinder source notes](orthofinder_hog/README.md): provenance and adaptation API.
- [Third-party notices](THIRD_PARTY_NOTICES.md): licenses and attribution.

<details>
<summary>Tool and method references retained from the consolidated guides</summary>

- [BUSCO user guide](https://busco.ezlab.org/busco_userguide),
  [MAFFT manual](https://mafft.cbrc.jp/alignment/software/manual/manual.html),
  [IQ-TREE partitions](https://iqtree.github.io/doc/Advanced-Tutorial),
  [IQ-TREE command reference](https://iqtree.github.io/doc/Command-Reference).
- [MMseqs2 guide and environment variables](https://github.com/soedinglab/MMseqs2/wiki),
  [CD-HIT user guide](https://www.bioinformatics.org/cd-hit/cd-hit-user-guide).
- [SciPy complete linkage](https://docs.scipy.org/doc/scipy/reference/generated/scipy.cluster.hierarchy.linkage.html),
  [Silhouette: Rousseeuw, 1987](https://doi.org/10.1016/0377-0427(87)90125-7),
  [Dunn, 1974](https://doi.org/10.1080/01969727408546059).
- [Louvain: Blondel et al., 2008](https://doi.org/10.1088/1742-5468/2008/10/P10008),
  [NetworkX Louvain](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.community.louvain.louvain_communities.html),
  [Gephi modularity source](https://github.com/gephi/gephi/blob/master/modules/StatisticsPlugin/src/main/java/org/gephi/statistics/plugin/Modularity.java).
- [Davies–Bouldin](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.davies_bouldin_score.html),
  [Calinski–Harabasz](https://scikit-learn.org/stable/modules/generated/sklearn.metrics.calinski_harabasz_score.html),
  [NetworkX modularity](https://networkx.org/documentation/stable/reference/algorithms/generated/networkx.algorithms.community.quality.modularity.html),
  [hdbscan DBCV](https://hdbscan.readthedocs.io/en/latest/api.html#hdbscan.validity.validity_index).
- [Bioconda Rust build guidance](https://bioconda.github.io/contributor/guidelines.html#rust).

</details>

## Licenses and citation

Original oggi code carries the [BSD 2-Clause license](LICENSE). Bundled
OrthoFinder/ETE code retains GPL-3.0-only / GPL-3.0-or-later notices; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[orthofinder_hog/LICENSE](orthofinder_hog/LICENSE). The integrated distribution
must not be described as entirely BSD-only. External executables retain their
own licenses.

See the [project citation](README.md#citation).

## Native TBtools reports

See the [plugin inventory](docs/tbtools-plugins.md) for compatibility and
[issue #2](https://github.com/liushuotong/oggi/issues/2) for migration plans.
The existing Java host and RPC commands remain available as legacy paths.
Native reports use a separate executable and never install or invoke Java.
For source builds run `cargo build --locked --release --manifest-path tbtools_rs/Cargo.toml`.
For binary installs place the matching `oggi-tbtools` (`.exe` on Windows) in
the distribution's bin directory or set `OGGI_TBTOOLS_BIN` to its absolute path.
Restore executable permissions on Unix after unpacking a CI artifact.
The Python wheel alone does not install this binary.

Each report accepts a UTF-8 TSV and a fresh output path. The host opens the input
read-only and publishes the output only after a successful exit. Paths containing
parent traversal and output directories reached through symlinks are rejected.
The executable operates on stdin and stdout. Reports currently fit in memory.
Run `python -m unittest discover -s tests -p test_native_reports.py` after building.

### BUSCO Review

Count unique markers by status. Ignore unrecognized statuses and reject conflicting states.

`oggi busco-review --input tests/fixtures/native_reports/busco-review/valid.tsv -o busco-review.tsv`

ReportCore 29833ec shared fixture matched. Coverage limited to the tested cases. See the [expected output](tests/fixtures/native_reports/busco-review/expected.tsv).

### KEGG KO Counts

Count distinct first-column IDs per KO in subsequent columns. Repeated annotations count once.

`oggi kegg-ko-counts --input tests/fixtures/native_reports/kegg-ko-counts/valid.tsv -o kegg-ko-counts.tsv`

ReportCore 29833ec shared fixture matched. Coverage limited to the tested cases. See the [expected output](tests/fixtures/native_reports/kegg-ko-counts/expected.tsv).

### Plant GO Slim

Count direct GO identifiers per record, without parent propagation. Retain unmatched IDs as not_in_slim.

`oggi plant-go-slim --input tests/fixtures/native_reports/plant-go-slim/valid.tsv -o plant-go-slim.tsv`

ReportCore 29833ec shared fixture matched. Coverage limited to the tested cases. See the [expected output](tests/fixtures/native_reports/plant-go-slim/expected.tsv).

### TableTools.transpose

Transpose a rectangular TSV, including the first row. Reject ragged input.

`oggi table-transpose --input tests/fixtures/native_reports/table-transpose/valid.tsv -o table-transpose.tsv`

On macOS, TBtools-II 2.550 produced identical bytes for the valid fixture.
It accepted the ragged fixture, which the native command rejects. See the [expected output](tests/fixtures/native_reports/table-transpose/expected.tsv).

### TableTools.melt

Melt a wide TSV in row order. Preserve empty values and require unique row and column keys.

`oggi table-melt --input tests/fixtures/native_reports/table-melt/valid.tsv -o table-melt.tsv`

TBtools-II 2.550 omitted the header and accepted duplicate column labels.
The native command writes a header and rejects duplicate labels. See the [expected output](tests/fixtures/native_reports/table-melt/expected.tsv).

### TableTools.castLongToWide

Cast three columns in first-seen order. Reject duplicate cells and leave absent values empty.

`oggi table-cast --input tests/fixtures/native_reports/table-cast/valid.tsv -o table-cast.tsv`

By default the first row is a header. For headerless triples from TBtools-II
2.550 melt, pass `--no-header` to keep the first observation. This leaves the
top-left header cell blank. Native melt output already has a header.

TBtools-II 2.550 treated a header as data, joined duplicate values with a
semicolon and filled absent cells with `NA`. It failed on the valid native
fixture containing a trailing empty field. See the [expected output](tests/fixtures/native_reports/table-cast/expected.tsv).

### Optional reference check for maintainers

With JDK 11+ and the release binary available, run
`python scripts/check_report_reference.py`. This developer-only check compiles
oggi's own ReportCore in a temporary directory, with the same GO data, and
compares three valid cases and one rejection for each bundled report.
No JDK is needed for normal native use or the fixture tests.

### Matrix heatmap

`oggi matrix-heatmap --input tests/fixtures/native_reports/matrix-heatmap/valid.tsv --title "Measurements" -o heatmap.svg`

The header and first column supply unique labels. Blank cells and NA appear gray.
Other cells must be finite numbers. Use SVG for vector output. PNG and raster PDF
require local fonts. Layout and colors are independent of the TBtools-II RPC
renderer. The [fixture](tests/fixtures/native_reports/matrix-heatmap/expected.svg)
checks the native rendering without a title. Original RPC parity is pending.

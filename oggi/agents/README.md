# oggi agents

Run `oggi agents` inside an analysis workspace. The Rust TUI communicates with
one Python session over JSON lines. The same tool registry serves the command
palette, the planner and the executor.

| Directory | Responsibility |
| --- | --- |
| [entrypoints](entrypoints/tui.py) | Parse launch options and start the terminal in the chosen workspace. |
| [rust](rust/) | Main event loop, bridge protocol, application state, keyboard input, rendering and frontend tests. |
| [agents](agents/) | Maintain the conversation and draft plans from user requests and tool observations. |
| [llm](llm/provider.py) | Choose the existing Chat Completions API, OGGI's ChatGPT plan connection, or an explicitly selected local Codex CLI login. |
| [analysis_dag](analysis_dag/) | Compose the family, phylogeny and combined workflows and validate the ordered steps against native command arguments. |
| [execution](execution/executor.py) | Run analysis steps, check outputs and write logs and run records. |
| [tools](tools/registry.py) | List all native and standalone tools by biological task. BLAST and HMMER belong to member identification, MAFFT and IQ-TREE to phylogeny, MCScanX to synteny, and MEME to motif analysis. |
| [readiness.py](analysis_dag/readiness.py) | Check declared inputs, upstream outputs and standalone executable availability before execution. |
| [research](research/pipeline.py) | Project-chat research stages and substeps, per-substep skill bindings and hard output checks, draft approval tokens and immutable artifacts. |
| [runtime](runtime/store.py) | Durable event cursors, idempotent inboxes, resumable subagents, ordered permission rules and independently reviewed Goals. |

To trace a request, start at [tui_bridge.py](tui_bridge.py), then follow
[conversation.py](agents/conversation.py). Natural-language input goes to
[planner.py](agents/planner.py). The planner and built-in recipes produce the
same [step format](analysis_dag/plan.py). Tool help comes from native parsers and installed programs. The session runs without loading skills.
### Automatic execution

Workspaces without a saved permission policy default to **Full access** (`open`) with automatic execution enabled. Existing policies are preserved. Full access suspends saved rules. In ordinary chat the model can run commands with the current user's privileges, including outside the workspace. Use a trusted workspace and model. To review plans first, enter `/plan` or turn off automatic execution in **Settings → General**. To restrict access, choose a different mode in **Settings → Agents → Permissions**.

Chat can search text with `grep`, write or edit workspace files with `write_file` and `edit_file`, and run commands with `run_command`. File tools back up existing files under `.oggi/backups/`. Shell commands do not have this backup protection. Command logs and analysis records are under `.oggi/agent-runs/`. The command timeout defaults to 120 seconds and can be set up to 1800 seconds.

API sessions use individually named functions when supported. Adjacent independent reads can run concurrently. Writes and commands run in order. Automatic plan failures return preflight issues or a bounded log excerpt to the current turn. A revised plan can reuse completed steps with unchanged inputs and outputs. Partial files stay in place. Review those files before reusing their paths. The default limits are 60 tool calls and three repair attempts after the first failure per turn. Both are configurable per workspace in General settings.

Manual drafts remain available. Use `/check` to inspect a draft offline and `/run` to execute it. The executor checks the inputs again and records the outcome in the run manifest.

### Input checks and output previews

Both hand-written and model-generated steps bind common tool arguments to file dependencies.
For example, MAFFT checks its input alignment, and BUSCO checks its manifest or input FASTA.
Local lineage paths are checked; versioned BUSCO dataset names and opaque database prefixes are left to the tool.
For existing identify and subcoli manifests, the check follows protein and BED
paths. It checks HMMER, DIAMOND and Matplotlib when required by those steps or
figures. It detects existing destinations for figure, family-counts, paper-tables
and compare-loci. A ready plan still depends on valid sequence data, databases
and any additional runtime dependencies of the selected tools.

Use `/results` for the latest run summary or `/results "relative/output file.fa"` to read the first
8192 bytes of a completed output. Captured standard output and declared output files are both eligible.
The natural-language planner receives a list of available result paths and uses the same preview function.
Only recorded, existing regular files inside the current workspace can be previewed.
Reading a result does not run any tools or change a plan.

### Durable runtime and bounded text reads

The planner's `read_text` action reads workspace UTF-8 text in chunks of at most 12000 characters using `offset` and `next_offset`. Binary files and files with likely credentials are rejected. Observations over 16000 characters are written in full to `.oggi/agent-output/` with a bounded preview and a path for subsequent `read_text` calls.

Each workspace has a private `runtime.sqlite3` beside its automatic conversation records. It stores bounded trajectory events with monotonic cursors, idempotent inbox messages, subagent assignments and reports, permission rules, and explicit Goals. The desktop polls by cursor after reconnecting. Running subagents carry a process owner and heartbeat lease; only expired or legacy leases become paused, and recovery requires an explicit action in **Settings → Agents**. Inbox messages are consumed before the next model request. The final report, parent notification and inbox receipts commit in one SQLite transaction.

Outside full access, permission modes are standard, read-only and strict. Ordered rules match planner reads, delegation and agent execution targets with `*` wildcards. The last matching rule applies. Read-only mode blocks running plans and desktop research cycles. A reviewed `/run` satisfies execution rules marked review, while model-initiated reads marked review require an allowing rule.

Open **Goal mode** beside the project folder in the composer or from the active project menu. All chats in the workspace share one active goal, its turn count and its review result. The goal guides planning without approving execution. A goal needs an objective, a verifiable completion criterion, at least one local acceptance rule before completion, and an optional turn limit. Local rules check a workspace file, its SHA-256, or a fully completed run manifest. **Verify** evaluates those rules before and after a separate referee request. Completion requires passing local rules, an affirmative model verdict and passing referee checks. A blocked turn limit rejects further ordinary turns until the user pauses or resumes the Goal. The project panel shows the checks, turn limit, pause and resume controls, and the verdict.

## Planning

Enter `/plan` to switch to planning mode. You can include the goal on the
same line. Continue in ordinary language to refine the analysis. Enter
`/plan` again to review the draft or revisit the last reply. The footer
shows Plan while planning mode is active.

Use `/workflow` after a design discussion to turn the previous response into
commands, or include a request such as `/workflow Use the existing manifest`.
The agent can use the built-in family, phylogeny and combined recipes or
assemble registered commands directly. The explicit template syntax still
works offline. A written outline alone has no runnable steps.

Review the commands and `/check` before confirming or using `/run`.
Use `/plan off` to leave planning mode and keep the draft.

## Workspaces

Use `/workspace` to browse local folders and recently visited directories.
Type to filter, press ↑ or ↓ to select, → or Tab to browse, ← to go up,
Enter to switch and Esc to cancel. Type a dot to include hidden folders.

`/cd ~/Project` switches directly. Type part of a path and press Tab to
complete a folder. Paths can include spaces. Use `/cd ..` for the parent,
`/cd -` to return, and `/pwd` to see the full path.

The conversation, provider, model and thinking effort stay with you. Each
directory retains its own draft and last run while the terminal is open.
Review a restored draft with `/plan`. A running task stays in its original
directory. Wait for it to finish before switching. File searches, tool runs,
`/save` and `/resume` use the active workspace. Switching leaves the parent
shell and existing files untouched.

## Conversation history

The terminal saves each conversation after a turn, including its visible
dialogue, planning mode, draft and latest result. A fresh launch starts a new
chat. Open `/workspace` and press Enter on **Chats** or a recent folder to
choose a conversation. Select **Move** to carry the current conversation
into a folder with existing chats. Opening an empty folder moves there directly.

- `/resume` shows the current folder's conversations, newest first. Type to
  filter by title. Use ↑ and ↓ to select, Enter to open, and Esc to cancel.
- `/resume --last` opens the latest local conversation or manual checkpoint.
- `/new` starts an empty chat and retains the current model connection.
  Ctrl+N does the same in the conversation picker.
- `/save` still creates a manual checkpoint at `.oggi/session.json`.
  Choose **Manual** in the picker or use `/resume saved` to restore it.

Automatic history lives under `$XDG_STATE_HOME/oggi/sessions` (default
`~/.local/state/oggi/sessions`), grouped by the resolved workspace path. A
move keeps the previous folder's snapshot. The picker shows times in UTC+8.
History files contain chat text, so keep them private. Provider credentials
and execution approvals are excluded. Review restored steps with `/plan`.

### Desktop conversation controls

On macOS, the red close button and Command-W hide the main window. Active chat and research workers, pending input and integrated terminals stay in the app. Click the Dock icon to return. Command-Q quits the app and ends its local workers. Closing a detached pane still returns it to the main window.

- Type `#` to search project paths, use **+** to choose files or folders, or drag them into chat. Explicit external references extend `read_text` for that turn. For research, filter the folder listing and check individual sources. The limits are 96 KB of text, 32 MB per visual file and 256 MB of visual files in total.
- Use **+ → Attach images** for PNG and JPEG, paste screenshots or select the image icon on a file reference. Preview the thumbnail before sending. The limit is eight images and 20 MiB combined after PNG conversion. The desktop keeps local copies under `$XDG_STATE_HOME/oggi/screenshots` for drafts and resending. Only the initial successful model request includes image bytes.
- While a reply is in progress, edit, reorder or withdraw queued messages above the composer. The item under edit waits for Save, Cancel or Withdraw. Cancel keeps the original text in the queue. Use the up and down arrows in an empty composer to recall a submitted message and its attachments. **Steer now** sends a text correction at the next model or tool boundary. An already running command may finish. Right-click a saved message to fork the conversation or edit a user message in a new branch. Send the edited draft explicitly.
- Open **Tasks and drafts** beside Search to inspect task status, restore drafts or recover interrupted input. The private `desktop-input.json` file holds drafts and task information. Restarting never replays commands automatically.
- Open **+ → File changes in this chat** to review per-turn text changes and undo one file after verification. The project runtime database holds before and after versions. Explicit edits claim each file. Shell and workflow commands claim the project, and their side effects are outside editor undo.

In Full access with automatic execution enabled, **Start research** runs an attached workflow after validating the steps and inputs. **Preview flow** and `/research --plan` create a draft. A draft is checked again at launch. Model review and study stopping criteria remain part of the research process.

The interaction design draws on [Codex turn steering](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/turn.rs), [Codex fork boundaries](https://github.com/openai/codex/blob/main/codex-rs/core/src/thread_manager.rs), [VS Code pending requests](https://github.com/microsoft/vscode/blob/main/src/vs/workbench/contrib/chat/common/model/chatModel.ts) and [VS Code file undo](https://github.com/microsoft/vscode/pull/342469).

### Computer Use in the desktop app

In an ordinary project chat, ask oggi to operate a page or app. Use **+ → Computer Use** or `/computer` for the current preview, steps, takeover and settings. No separate service or MCP configuration is required. The plugin follows the existing project execution mode. Turning it off removes its tool from following requests and releases current controls. Plan-only turns, subagents and independent model panels have no computer access.

- The isolated browser has its own session and no access to the main window's IPC or the user's default browser profile. Use an HTTP(S) URL or a regular local project file. Downloads go to the project's `Downloads` directory with exclusive filenames. Attach individual files to the current turn to make them available for an explicitly requested upload.
- On macOS 14+, the app includes a native Swift helper. macOS Accessibility is needed for input. Screen Recording is needed for window screenshots and local OCR. Check the application's status under **Settings → Tools & extensions → Computer Use**. The isolated browser does not need either system grant. The selected native app remains open when the worker releases control.
- Models with native functions and models using the JSON action format share the same snapshot and element references. Screenshots are opt-in per model request and can be disabled globally. Supported visual transports receive a transient PNG. Other models get text, controls and available local OCR. The target app may expose only a partial tree. Avoid operating on sensitive windows, since custom-drawn content may lack accessibility metadata.
- Each action consumes the current snapshot. Observe again if a control changed. User interaction with the controlled view, takeover or cancellation stops the action loop. The local preview is refreshed after operations and is independent of model image delivery. The activity log contains action summaries, not screenshot bytes.

Run the standalone browser checks with `electron computer-browser.smoke.cjs` and the complete local chat checks with `electron computer-use.smoke.cjs` from `desktop/electron` after building the frontend. The default checks use temporary projects and loopback model responses. To include the macOS Calculator integration test, compile the helper as described in [the native driver notes](../../desktop/electron/native/README.md) and set `OGGI_TEST_NATIVE=1`.

## Model access

Start with `oggi agents` and enter `/model`. Choose ChatGPT or a configured API
provider, then select a model. Type to filter either list. Press Enter to
confirm or Esc to go back. The active connection changes only after you select
a model. To add ChatGPT to the picker, sign in once with `/login`.

| Start the terminal with | Account and billing | Setup |
| --- | --- | --- |
| `--provider chatgpt` | Your ChatGPT account grants plan access to OGGI on this computer. | Enter `/login`, complete the browser flow and enable plan sharing. Use `/account` to see the selected account. |
| `--provider api` | Custom Chat Completions, native Anthropic Messages, or a provider in the optional pi-ai catalog. | Configure with `/api` and select a saved connection with `/model`. Existing `OPENAI_COMPATIBLE_*` variables still configure the custom endpoint. |
| `--provider codex` | The ChatGPT account already signed in to the local official Codex CLI. | Run `codex login` once, then enter `/login codex` in OGGI. Tested with Codex CLI 0.144.6. It must support `exec --ignore-user-config`, `--ephemeral` and `--output-schema`. |

Use `/provider` to inspect the active mode and `/provider MODE` to change it for
this session. At startup, the command-line flag takes precedence, followed by
`OGGI_AGENT_PROVIDER`, then an existing API configuration, then a saved OGGI
ChatGPT login. Without any configuration the offline commands still work.
Saving a connection with `/api` selects API mode, including when opened from ChatGPT or Codex. Cancelling the form leaves the current route unchanged. Switching providers clears the short conversational history. The current draft
and the most recent run summary remain part of the analysis session and can be
sent to the newly chosen provider when you ask a question. No provider is
retried through another billing route.

### OGGI ChatGPT accounts

- `/login new` opens a fresh browser account selector. `/login again`
  reauthorizes the selected registration. A denied or cancelled login never
  stores a new usable credential.
- `/account NUMBER` selects an existing registration. A star in `/account`
  marks the selected account. If it was disconnected, use `/login` to reconnect.
- In `/model`, choose ChatGPT to load the account's models. Use ↑ and ↓ to select a model,
  Enter to confirm and Esc to close. `/model list` prints the catalog.
  `/model NAME` selects a model for this session. Without an explicit selection OGGI uses the first
  visible model from the catalog. `OGGI_CHATGPT_MODEL` and `OGGI_CODEX_MODEL`
  set separate defaults for the two ChatGPT routes.
- `/effort` lists the selected model's supported Responses API reasoning levels.
  Choose a level or enter a command such as `/effort high`. OGGI remembers the
  setting per model. `/effort default` lets the service choose the level.
- `/logout` in `chatgpt` mode attempts to revoke and clears this OGGI
  registration's credentials. Other saved OGGI accounts and the Codex CLI's
  login are unaffected. Review plan usage and limits in [ChatGPT settings](https://chatgpt.com/settings/usage).

The built-in login uses the [public Sign in with ChatGPT protocol](https://developers.openai.com/siwc/token-sharing-open-source).
OGGI verifies the identity token, checks the user's plan grant and sends approved
model requests to the [streaming Responses API](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference).
OGGI saves its own credentials on POSIX systems under
`${XDG_CONFIG_HOME:-~/.config}/oggi/agents/chatgpt.json` with owner-only
permissions (0600 in a 0700 directory). Keep this file private. Browser
sign-in uses an IPv4 loopback callback on the computer running OGGI.

The optional `codex` route lets the CLI manage its own credentials. Each
planner request runs from a temporary directory in read-only mode, with
the CLI's shell, apps and multi-agent features disabled. Both ChatGPT routes
return actions to the same OGGI planner. Approve the current reviewed plan in context
or use `/run`. Switching accounts or API profiles keeps the draft and clears its
confirmation. Use `/plan` to review it again before approving in conversation.

For a real terminal check on artificial data, install `pexpect` and `pyte` in
the development environment, put MAFFT on PATH and run
`python tests/manual/agents_terminal.py --provider chatgpt --workspace /tmp/oggi-test-new`
from the source root. The directory must be new. This opt-in check opens the
actual Rust terminal and makes a real planning request using the chosen provider.

### Inspecting a run

The status line shows the current session's run ID and the status written to its
manifest. The final idle/running indicator describes the conversation turn.
The plan panel shows what happened to each step. A blocked plan does not start
any tools. Preflight checks declared paths and recognized file arguments. It
does not validate biological content or guarantee an external program will finish.

Use `/results` for the latest manifest summary. Use `/results "aligned.fa"`
to read a registered output directly without a model request or another tool
run. A file captured from stdout is also a registered output. Previews are
limited to 8192 bytes and to files in the workspace from completed steps of the
latest run. Restarting the terminal starts a new session.

Ctrl-C during a compatible API call closes the local request and releases the
turn. Whether the remote service stops inference or charges for work already
performed depends on that service.

## Research in conversation

Ask a question in ordinary language, for example “用 data.csv 检验 a 能否预测 y，做消融和独立验证”.
Review the proposed study and approve it like any other plan. Discussion stays in chat.
The built-in prediction workflow accepts complete CSV/TSV tables of 40–4000
independent rows up to 8 MB. Repeated samples or grouped observations need a
separate design. The agent searches literature, collects independent proposals,
selects a protocol, executes and scores locally, tests ablations, freezes the
candidate before validation, then reviews the draft and audits the evidence.
An early stop or checkpoint is visible in the run log.

Configure two different models once in ~/.config/oggi/research.json.
Use a trusted command with a fixed argument list or a Chat Completions API.
Command routes read a prompt on stdin or through a {prompt} argument and
return a JSON object with response and optional usage fields. API routes
use url_env and key_env, or an existing profile filename and a pinned endpoint.
API usage may incur charges. Keep credentials out of command arguments and the journal.
Search terms go to public literature services. The models receive the question,
column descriptions, methods, evidence and summaries. Approve only material
suitable for those providers. See the [example configuration](../../tests/research/examples/automation.json). The workspace is the data root.
For operator-prepared repository, suite or paper jobs, register a JSON map in
~/.config/oggi/research-projects.json. Each entry has kind, question, config and
manifest paths relative to the registry. Register only trusted local projects.
Repository runs require Docker and paper figures require matplotlib.

The workspace journal lives in .oggi/research/journal.sqlite3. Ask what happened
or ask to continue the same study after reopening the workspace. Each accepted
stage is committed with its evidence. A malformed or truncated model response can be retried once on its own route.
Budgeted stages reserve funds before another attempt. A running or expired lease never triggers automatic
re-execution. Inspect the recorded output and any external jobs before authorizing
a retry. Restoring a conversation does not undo external writes or jobs.

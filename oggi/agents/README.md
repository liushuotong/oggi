# oggi agents

Run `oggi agents` inside an analysis workspace. The Rust TUI communicates with
one Python session over JSON lines. The same tool registry serves the command
palette, the planner and the executor.

| Directory | Responsibility |
| --- | --- |
| [entrypoints](entrypoints/tui.py) | Parse launch options and start the terminal in the chosen workspace. |
| [rust](rust/) | Main event loop, bridge protocol, application state, keyboard input, rendering and frontend tests. |
| [agents](agents/) | Maintain the conversation and draft plans from user requests and tool observations. |
| [llm](llm/provider.py) | Send requests to the configured model endpoint. |
| [analysis_dag](analysis_dag/) | Compose the family, phylogeny and combined workflows and validate the ordered steps against native command arguments. |
| [execution](execution/executor.py) | Run the reviewed steps, check outputs and write logs and run records. |
| [tools](tools/registry.py) | List all native and standalone tools by biological task. BLAST and HMMER belong to member identification, MAFFT and IQ-TREE to phylogeny, MCScanX to synteny, and MEME to motif analysis. |
| [readiness.py](analysis_dag/readiness.py) | Check declared inputs, upstream outputs and standalone executable availability before execution. |

To trace a request, start at [tui_bridge.py](tui_bridge.py), then follow
[conversation.py](agents/conversation.py). Natural-language input goes to
[planner.py](agents/planner.py). The planner and built-in recipes produce the
same [step format](analysis_dag/plan.py). Tool help comes from native parsers and installed programs. The session runs without loading skills.
Use `/check` to inspect the draft offline. Confirm the displayed plan in the conversation to start it. The executor repeats the check, records any blockers, then launches each ready
step in the workspace and records its outcome in the run manifest.

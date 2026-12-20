"""Local instruction discovery for the terminal and the desktop editor."""
from pathlib import Path

from . import instructions


def describe(workspace):
    files = [{k: entry[k] for k in ("path", "scope", "truncated", "blocked")}
             for entry in instructions.load(workspace)]
    return {
        "files": files,
        "project": str(Path(workspace).resolve() / "AGENTS.md"),
        "global": str(instructions.global_home() / "AGENTS.md"),
        "codex": str(instructions.codex_home() / "AGENTS.md"),
    }


def summary(workspace):
    info = describe(workspace)
    lines = [f"{entry['scope']} · {entry['path']}" + (" (skipped: possible credential or binary content)" if entry["blocked"] else "") + (" (truncated)" if entry["truncated"] else "")
             for entry in info["files"]]
    if not lines:
        lines = ["No active AGENTS.md.", "Global: " + info["global"], "Workspace: " + info["project"]]
    return "\n".join(lines)


def initialize(workspace):
    """Create a local starting point only when the user explicitly runs /init."""
    path = Path(workspace) / "AGENTS.md"
    override = path.with_name("AGENTS.override.md")
    if override.exists() or override.is_symlink():
        return f"Existing override: {override}. No files changed."
    try:
        with path.open("x", encoding="utf-8") as handle:
            handle.write("# Project instructions\n\n"
                         "Describe the analysis plan before running it. Preserve original inputs.\n"
                         "Record tool versions, parameters and output paths for reproducibility.\n")
    except FileExistsError:
        return f"Already exists: {path}. No files changed."
    return f"Created {path}. Edit the project instructions before your next request."

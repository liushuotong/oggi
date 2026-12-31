"""Select analysis executables within a single desktop bridge process.

Each bridge owns one Session and serializes changes while its worker is idle.
The desktop Python process and its already imported modules never change.
"""
import os
from pathlib import Path
import sys

import oggi

from . import diagnostics

_KEYS = ("PATH", "CONDA_PREFIX", "CONDA_DEFAULT_ENV", "PYTHONPATH", "PYTHONHOME",
         "OGGI_AGENT_TUI_BIN", "OGGI_REDUCE_RS", "OGGI_SUBCOLI_LIB")
_original = None
_selected = None


def current():
    if _selected is not None:
        return {**_selected, "commands": list(_selected["commands"])}
    commands = sorted(set(oggi.NATIVE_PARSERS) | set(oggi.TOOL_CLIS))
    return dict(mode="bundled", python=sys.executable, path=sys.prefix, version=oggi.__version__,
                commands=commands, note="Using the desktop runtime and its original tool paths.")


def legacy_commands():
    from oggi.cli import LEGACY_SCHEMAS
    return tuple(k for k in LEGACY_SCHEMAS if _selected and k in _selected["commands"])


def _conda(requested=None):
    from oggi.cli import LEGACY_SCHEMAS
    supported = set(oggi.NATIVE_PARSERS) | set(oggi.TOOL_CLIS) | set(LEGACY_SCHEMAS)
    reason = "No local Conda environment named oggi was found."
    for python, active in diagnostics._interpreters(Path.home()):
        if active or requested and str(python) != requested:
            continue
        # Switching uses the executable catalog. Importing optional scientific
        # libraries on a cold start belongs in the separate diagnostics report.
        info = diagnostics._inspect(python, False, commands_only=True)
        if info["error"] or not info["oggi"]:
            reason = "Cannot import oggi in the Conda environment. Check diagnostics."
            continue
        commands = sorted(supported.intersection(info["commands"]))
        if not commands:
            reason = "Conda oggi has no compatible analysis commands."
            continue
        prefix = python.parent if os.name == "nt" else python.parent.parent
        note = f"Analysis uses Conda oggi {info['oggi']}. Desktop stays on oggi {oggi.__version__}."
        if info["oggi"] != oggi.__version__:
            note += " Command options may differ between versions."
        return dict(mode="conda", python=str(python), path=str(prefix), version=info["oggi"],
                    commands=commands, note=note)
    raise ValueError(reason)


def _restore(values):
    for key, value in values.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def apply(session, choice, python=None):
    """Apply only an explicit GUI selection, preserving the conversation and draft."""
    global _original, _selected
    if choice not in ("bundled", "conda"):
        raise ValueError("Choose bundled or conda.")
    if session.run_state[1] == "running":
        raise ValueError("Finish the active run before switching environments.")
    if choice == "bundled" and _selected is None:
        return current()
    # Finish all checks before touching PATH, the active selection or approvals.
    selection = _conda(python) if choice == "conda" else None
    if selection == _selected:
        return current()
    before = {key: os.environ.get(key) for key in _KEYS}
    original = _original or before
    if selection is None:
        values = original
    else:
        paths = diagnostics.tool_path(Path(selection["python"]))
        if original["PATH"]:
            paths += os.pathsep + original["PATH"]
        # Do not leak the bundle's native helper overrides or Python module
        # search path into Conda CLI children or external tools' subprocesses.
        values = dict.fromkeys(_KEYS)
        values.update(PATH=paths, CONDA_PREFIX=selection["path"], CONDA_DEFAULT_ENV="oggi")
    try:
        _restore(values)
    except (OSError, ValueError):
        _restore(before)
        raise
    _original = original if selection else None
    _selected = selection
    session.review_id = None
    if session.steps:
        # /run in planning mode first shows the plan if no current review exists.
        session.plan_mode = True
    return current()


def native_command(tool, args):
    """Return None for the registry's normal bundled command."""
    selected = _selected
    if selected is None:
        return None
    if tool not in selected["commands"]:
        raise ValueError(f"{tool} is unavailable in Conda oggi {selected['version']}.")
    if not Path(selected["python"]).is_file():
        raise ValueError("The selected Conda interpreter is no longer available.")
    return [selected["python"], "-I", "-B", "-X", "utf8", "-m", "oggi", tool, *args]

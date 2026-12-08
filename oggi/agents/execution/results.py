"""Read bounded previews only from outputs of completed steps in the current workspace."""
from pathlib import Path

LIMIT = 8192

def _recorded(result):
    recorded = dict.fromkeys(name for item in (result or {}).get('steps', ())
                         if item.get('status') == 'completed'
                         for name in [*item.get('outputs', ()), item.get('stdout')] if name)
    if result and result.get("status") == "completed" and result.get("interpretation"):
        recorded[result["interpretation"]] = None
    return recorded

def _local_file(name, workspace):
    try:
        path = (workspace / name).resolve(strict=True)
        if path.is_relative_to(workspace.resolve()) and path.is_file():
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None

def available_outputs(result, workspace):
    return [name for name in _recorded(result) if _local_file(name, workspace)]

def preview(result, workspace, name):
    if not isinstance(name, str) or Path(name) not in {Path(p) for p in _recorded(result)}:
        return 'Choose an output recorded in the latest completed steps.'
    path = _local_file(name, workspace)
    if path is not None:
        try:
            with path.open('rb') as source:
                data = source.read(LIMIT)
            return f'Output preview (up to {LIMIT} bytes):\n' + data.decode('utf-8', errors='replace')
        except OSError:
            pass
    return 'The recorded output is unavailable for preview in this workspace.'

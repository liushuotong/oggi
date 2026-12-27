"""Workspace actions for the conversation. These are not workflow CLI commands."""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import time
from uuid import uuid4

from ..execution.executor import _tail, file_version, safe_detail, stop_process
from ..runtime import changes, text


def _schema(description, properties, required):
    return {"description": description, "parameters": {
        "type": "object", "properties": properties, "required": required, "additionalProperties": False}}


_STR = {"type": "string"}
_SKIP_DIRS = text._BLOCKED_PARTS | {".oggi"}
SCHEMAS = {
    "grep": _schema("Search workspace text by line with a regular expression. Optional glob filters filenames.",
                    {"pattern": _STR, "path": _STR, "glob": _STR,
                     "context_lines": {"type": "integer", "minimum": 0, "maximum": 20},
                     "max_results": {"type": "integer", "minimum": 1, "maximum": 1000}}, ["pattern"]),
    "write_file": _schema("Create or replace a UTF-8 file in the workspace. Existing files are backed up.",
                          {"path": _STR, "content": _STR}, ["path", "content"]),
    "edit_file": _schema("Replace an exact unique string in a workspace file. Set replace_all for all matches.",
                         {"path": _STR, "old_string": _STR, "new_string": _STR,
                          "replace_all": {"type": "boolean"}}, ["path", "old_string", "new_string"]),
    "run_command": _schema("Run a local command. Supply argv (preferred) or a shell command, never both. "
                           "cwd defaults to the workspace. Timeout in seconds. Do not include credentials.",
                           {"argv": {"type": "array", "items": _STR, "minItems": 1},
                            "command": _STR, "cwd": _STR,
                            "timeout": {"type": "number", "exclusiveMinimum": 0, "maximum": 1800}}, []),
}


def _check_cancel(cancel):
    if cancel.is_set():
        raise InterruptedError("Cancelled")


def _inside(root, name):
    if not name.strip() or "\0" in name:
        raise ValueError("A workspace path is required.")
    path = (root / Path(name).expanduser()).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Path outside the workspace.")
    if any(part.lower() in _SKIP_DIRS for part in path.relative_to(root).parts):
        raise ValueError("Protected directory.")
    return path


def _private_dir(root, relative):
    folder = root / ".oggi" / relative
    if folder.resolve() != folder or not folder.is_relative_to(root):
        raise ValueError("Unsafe workspace storage path.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _read(root, path):
    text._safe_path(root, str(path))
    if path.stat().st_size > text.MAX_FILE_BYTES:
        raise ValueError("File exceeds 32 MiB.")
    with path.open("rb") as stream:
        data = stream.read(text.MAX_FILE_BYTES + 1)
    if len(data) > text.MAX_FILE_BYTES or b"\0" in data:
        raise ValueError("Expected a UTF-8 text file up to 32 MiB.")
    value = data.decode("utf-8")
    if text._contains_private(path, value):
        raise ValueError("File may contain credentials.")
    return value


def _write(root, args, turn_id, cancel, path):
    relative = path.relative_to(root)
    if (path.name.lower() in text._BLOCKED_NAMES or path.name.lower().startswith(".env.")
            or re.search(r"(?:^|[._-])(?:api[_-]?key|private[_-]?key|secret|passwd|password)(?:[._-]|$)", path.name, re.I)
            or path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".keystore"}):
        raise ValueError("Protected file.")
    version = file_version(path) if path.exists() else None
    original = _read(root, path) if version else None
    result = {"path": relative.as_posix()}
    if "content" in args:
        content = args["content"]
    else:
        if original is None:
            raise ValueError("File not found.")
        old = args["old_string"]
        if not old:
            raise ValueError("old_string cannot be empty.")
        count = original.count(old)
        if count == 0 or (count != 1 and not args.get("replace_all")):
            raise ValueError(f"Found {count} matches. Read the file and supply a unique old_string.")
        if len(original) + count * (len(args["new_string"]) - len(old)) > text.MAX_FILE_BYTES:
            raise ValueError("Edited file exceeds 32 MiB.")
        content = original.replace(old, args["new_string"])
        result["replacements"] = count
    if "\0" in content or text._contains_private(path, content):
        raise ValueError("Cannot write binary data or credentials.")
    data = content.encode("utf-8")
    if len(data) > text.MAX_FILE_BYTES:
        raise ValueError("File exceeds 32 MiB.")
    _check_cancel(cancel)
    if version and not re.fullmatch(r"[\w-]{1,128}", str(turn_id)):
        raise ValueError("Invalid turn ID.")

    def check_version():
        if path.resolve() != path or version != (file_version(path) if path.exists() else None):
            raise changes.Conflict("File changed during edit. Read it again.")

    if content == original:
        # Preserve the inode and the previous undo token. Even a no-op must
        # reject stale input and respect another session's write claim.
        with changes.record(root, path, original, data):
            check_version()
        if "replacements" in result:
            result["replacements"] = 0
        return {**result, "bytes": len(data), "unchanged": True}
    path.parent.mkdir(parents=True, exist_ok=True)
    if version:
        folder = _private_dir(root, Path("backups") / str(turn_id) / relative.parent)
        backup = folder / path.name
        # Keep the first snapshot intact across successive edits in the same turn.
        if backup.is_symlink() or backup.exists():
            backup = _private_dir(root, Path("backups") / str(turn_id) / uuid4().hex / relative.parent) / path.name
        with os.fdopen(os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as stream:
            stream.write(original.encode("utf-8"))
        result["backup"] = backup.relative_to(root).as_posix()
    descriptor, filename = tempfile.mkstemp(dir=path.parent)
    tmp = Path(filename)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if version:
            tmp.chmod(stat.S_IMODE(path.stat().st_mode) & 0o777)
        _check_cancel(cancel)
        with changes.record(root, path, original, data):
            check_version()
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return {**result, "bytes": len(data)}


def _process_options():
    return ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
            else {"start_new_session": True})


def _candidates(root, target, pattern, cancel):
    if target.is_file():
        yield target
        return
    if not target.is_dir():
        raise ValueError("Search path not found.")
    # Use rg to narrow the file set. Both paths apply the same per-file permission,
    # text/credential checks, line numbers, context and result limits below.
    rg = shutil.which("rg")
    if rg:
        argv = [rg, "--no-config", "--no-ignore", "--hidden", "--files-with-matches", "--null",
                "--crlf", "--max-filesize", str(text.MAX_FILE_BYTES),
                *("--glob=!" + name for name in sorted(_SKIP_DIRS)), "--", pattern, str(target)]
        with subprocess.Popen(argv, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, **_process_options()) as proc:
            while True:
                if cancel.is_set():
                    stop_process(proc)
                    _check_cancel(cancel)
                try:
                    output, _ = proc.communicate(timeout=.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
        if proc.returncode in (0, 1):
            for name in output.split(b"\0"):
                if name:
                    yield Path(os.fsdecode(name))
            return
        # Some Python regex features (e.g. lookahead) are unavailable in rg.
    for base, dirs, files in os.walk(target):
        _check_cancel(cancel)
        dirs[:] = sorted(d for d in dirs if d.lower() not in _SKIP_DIRS)
        for name in sorted(files):
            yield Path(base) / name


def _grep(root, args, cancel, permission_check):
    path = _inside(root, args.get("path", "."))
    if permission_check:
        permission_check("read", path.relative_to(root).as_posix())
    glob = args.get("glob")
    pattern = args["pattern"]
    if not pattern or "\0" in pattern or len(pattern) > 4096:
        raise ValueError("Supply a regular expression of 1–4096 characters.")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression: {exc}") from exc
    nearby = args.get("context_lines", 0)
    limit = args.get("max_results", 100)
    matches, size, skipped = [], 0, 0
    truncated = False
    for candidate in _candidates(root, path, pattern, cancel):
        _check_cancel(cancel)
        relative = candidate.relative_to(root)
        if any(part.lower() in _SKIP_DIRS for part in relative.parts):
            continue
        if glob and not (relative.match(glob) or relative.match(glob.removeprefix("**/"))):
            continue
        try:
            if candidate.is_symlink() or candidate.resolve() != candidate:
                continue
            if permission_check and candidate != path:
                permission_check("read", relative.as_posix())
            content = _read(root, candidate)
        except InterruptedError:
            raise
        except (OSError, ValueError):
            skipped += 1
            continue
        # Keep only the previous context and the active line for large tables.
        content = content.replace("\r\n", "\n")
        start, index, previous = 0, 1, []
        while start < len(content):
            _check_cancel(cancel)
            end = content.find("\n", start)
            if end < 0:
                end = len(content)
            line = content[start:end]
            match = regex.search(line)
            if match:
                if len(matches) >= limit or size >= 2_000_000:
                    truncated = True
                    break
                offset = max(0, match.start() - 8000) if len(line) > 16000 else 0
                row = {"path": relative.as_posix(), "line": index, "text": line[offset:offset + 16000]}
                if len(line) > 16000:
                    row.update(truncated=True, offset=offset)
                if nearby:
                    row["before"] = previous.copy()
                    row["after"] = content[end + 1:end + 16001].splitlines()[:nearby]
                matches.append(row)
                size += len(json.dumps(row, ensure_ascii=False))
            if nearby:
                previous.append(line[:1000])
                previous = previous[-nearby:]
            index += 1
            start = end + 1
        if truncated:
            break
    result = {"matches": matches, "truncated": truncated, "skipped": skipped}
    return json.loads(text.externalize(root, json.dumps(result, ensure_ascii=False)))


def _run(root, args, cancel):
    if ("command" in args) == ("argv" in args):
        raise ValueError("Supply exactly one of command or argv.")
    shell = "command" in args
    command = args["command"] if shell else args["argv"]
    if not command or not (command if shell else command[0]).strip():
        raise ValueError("Empty command.")
    cwd = (root / Path(args.get("cwd", ".")).expanduser()).resolve(strict=True)
    if not cwd.is_dir():
        raise ValueError("cwd must be a directory.")
    timeout = args.get("timeout", 120)
    folder = _private_dir(root, "agent-runs")
    log = folder / ("cmd-" + uuid4().hex + ".log")
    start = time.monotonic()
    timed_out = False
    # Spool without a pipe so an inherited descriptor cannot stall cancellation.
    credentials = [value.encode() for key, value in os.environ.items()
                   if len(value) >= 6 and re.search("key|token|secret|password|credential", key, re.I)]
    with tempfile.TemporaryFile() as raw:
        with subprocess.Popen(command, shell=shell, cwd=cwd, stdin=subprocess.DEVNULL, stdout=raw,
                              stderr=subprocess.STDOUT, **_process_options()) as proc:
            while proc.poll() is None:
                remaining = timeout - (time.monotonic() - start)
                if remaining <= 0 or cancel.wait(min(.1, remaining)):
                    stop_process(proc)
                    timed_out = not cancel.is_set()
                    break
        _check_cancel(cancel)
        raw.seek(0)
        with os.fdopen(os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
            while line := raw.readline(1024 * 1024):
                if not line.endswith(b"\n") and len(line) == 1024 * 1024:
                    # A partial line can split a key/value pair across chunks.
                    while line and not line.endswith(b"\n"):
                        line = raw.readline(1024 * 1024)
                    out.write(b"[oversized line omitted]\n")
                    continue
                _check_cancel(cancel)
                for secret in credentials:
                    line = line.replace(secret, b"[redacted]")
                if text._PRIVATE.search(line.decode("utf-8", errors="replace")):
                    line = b"[redacted]\n"
                out.write(line)
    _check_cancel(cancel)
    preview = safe_detail(_tail(log, False), 6000)
    result = {"status": "failed" if timed_out or proc.returncode else "completed",
              "log": log.relative_to(root).as_posix(), "output": preview,
              "truncated": log.stat().st_size > 6000, "returncode": proc.returncode,
              "timed_out": timed_out, "elapsed_ms": int((time.monotonic() - start) * 1000)}
    if timed_out:
        result["error"] = f"Command timed out after {timeout} seconds."
    return result


def execute(name, args, workspace, cancel, turn_id, *, permission_check=None):
    """Dispatch a validated tool call from the planner's current permission scope."""
    _check_cancel(cancel)
    if name not in SCHEMAS or not isinstance(args, dict):
        raise ValueError("Unknown workspace tool or invalid arguments.")
    schema = SCHEMAS[name]["parameters"]
    properties = schema["properties"]
    if set(args) - properties.keys() or not all(key in args for key in schema["required"]):
        raise ValueError(f"Unexpected or missing {name} fields.")
    for key, value in args.items():
        spec = properties[key]
        kind = spec["type"]
        if (kind == "string" and not isinstance(value, str)
                or kind == "boolean" and type(value) is not bool
                or kind == "array" and (not isinstance(value, list) or not all(isinstance(v, str) for v in value))
                or kind == "integer" and (type(value) is not int or not spec["minimum"] <= value <= spec["maximum"])
                or kind == "number" and (type(value) not in (int, float) or not 0 < value <= spec["maximum"])):
            raise ValueError(f"Invalid {name} argument: {key}.")
    root = Path(workspace).resolve(strict=True)
    if name == "grep":
        value = _grep(root, args, cancel, permission_check)
    elif name == "run_command":
        with changes.mutation(root):
            value = _run(root, args, cancel)
    else:
        path = _inside(root, args["path"])
        with changes.mutation(root, path):
            value = _write(root, args, turn_id, cancel, path)
    return {"status": "completed", **value}

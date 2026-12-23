"""Local pointers to private checkpoints. No commands or approval state cross the link."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from . import checkpoint


def _private(path):
    # Never follow a shared/symlinked handoff directory, even under custom XDG paths.
    if not path.is_absolute():
        raise ValueError("XDG_STATE_HOME must be absolute.")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or (os.name != "nt" and
            (info.st_uid != os.getuid() or info.st_mode & 0o077)):
        raise ValueError("Use a private oggi link directory.")
    return path


def _root():
    return _private(checkpoint.store().parent / "link")


def _directory(workspace):
    return _private(_root() / checkpoint.folder(workspace).name)


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(json.dumps(data).encode())
            stream.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def _read(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_size > 65536 or
            (os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
        raise ValueError("Invalid local link record.")
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Invalid local link data.")
    return data


def _checkpoint(workspace, key):
    if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid conversation ID.")
    path = checkpoint._path(workspace, key)
    if path.is_symlink() or not path.is_file():
        return None
    info = path.stat()
    return (info.st_ino, info.st_size, info.st_mtime_ns)


def _pointer(workspace, desktop):
    return _directory(workspace) / ("desktop.json" if desktop else "terminal.json")


def _target(workspace, desktop):
    try:
        pointer = _read(_pointer(workspace, desktop))
        key = pointer.get("id")
        if pointer.get("path") == str(workspace) and _checkpoint(workspace, key):
            return key
    except (ValueError, OSError):
        pass
    return "new"


def publish(session, desktop):
    """Record only saved conversations. Call after switch and after every completed turn."""
    lock = getattr(session, "_link_lock", None)
    try:
        root = session.workspace.resolve()
        key = session.session_id
        stamp = _checkpoint(root, key)
        previous = getattr(session, "_link_version", None)
        if previous and previous[:2] == (root, key) and lock is None:
            # A refresh must never adopt another process's intervening write.
            if stamp != previous[2]:
                return
        session._link_version = (root, key, stamp)
        if stamp:
            path = _pointer(root, desktop)
            data = {"path": str(root), "id": key}
            try:
                if _read(path) == data:
                    return
            except (OSError, ValueError):
                pass
            _write(path, data)
    except (ValueError, OSError):
        pass
    finally:
        if lock is not None:
            lock.close()
            session._link_lock = None


def before_turn(session):
    """Detect a stale snapshot or a concurrent writer before making changes."""
    previous = getattr(session, "_link_version", None)
    if not previous or previous[2] is None or getattr(session, "_link_lock", None):
        return
    root, key, stamp = previous
    if (session.workspace.resolve(), session.session_id) != (root, key):
        return
    stream = None
    try:
        stream = (_directory(root) / (key + ".lock")).open("a+b")
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if _checkpoint(root, key) == stamp:
            session._link_lock = stream
            return
    except (OSError, ValueError):
        pass
    if stream:
        stream.close()
    session.session_id = uuid4().hex
    session.review_id = None
    session.notice("This conversation changed elsewhere. Continuing in a separate copy.")
    session.snapshot()


def request_desktop(session):
    """Called on startup only for an explicit oggi agents --link."""
    root = session.workspace.resolve()
    key = _target(root, True)
    if key != "new":
        session._link_open = {"path": str(root), "id": key}
    else:
        session.notice("No saved desktop conversation in this workspace.")


def _open_request():
    # Claim exactly one complete request even when several desktops are polling.
    source = _root() / "open.json"
    if not source.exists():
        return None
    claim = source.with_name(uuid4().hex + ".claimed")
    try:
        os.replace(source, claim)
        data = _read(claim)
        if not 0 <= time.time() - float(data["created"]) < 90:
            return None
        root = Path(data["path"])
        if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
            return None
        key = data["id"]
        if key != "new" and not _checkpoint(root, key):
            return None
        return {"path": str(root), "id": key}
    finally:
        claim.unlink(missing_ok=True)


def _events(session):
    import oggi
    root = session.workspace.resolve()
    directory = _directory(root)
    seen = getattr(session, "_link_seen", set())
    files = sorted(directory.glob("*.event"))[-64:]
    session._link_seen = {path.name for path in files}
    for path in files:
        if path.name in seen:
            continue
        try:
            event = _read(path)
            if (set(event) == {"tool", "status", "workspace", "time"} and event["workspace"] == str(root)
                    and (event["tool"] in oggi.NATIVE_PARSERS or event["tool"] in oggi.TOOL_CLIS)
                    and event["status"] in ("started", "completed", "failed", "cancelled")
                    and 0 <= time.time() - datetime.fromisoformat(event["time"]).timestamp() < 86400):
                yield event
        except (TypeError, ValueError, OSError, OverflowError):
            continue


def poll(session, desktop):
    """Call only when idle. The caller validates and switches via checkpoint.switch."""
    result = {"events": []}
    try:
        if desktop:
            target = _open_request()
            if target:
                result["open"] = target
            result["events"] = list(_events(session))
        elif getattr(session, "_link_open", None):
            result["open"] = session._link_open
            session._link_open = None
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        pass
    return result


def _notify(workspace, tool, status):
    try:
        directory = _directory(workspace)
        path = directory / f"{time.time_ns()}-{uuid4().hex}.event"
        _write(path, {"workspace": str(workspace), "tool": tool, "status": status,
                      "time": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")})
        for stale in sorted(directory.glob("*.event"))[:-64]:
            stale.unlink(missing_ok=True)
    except (ValueError, OSError):
        pass


@contextmanager
def observe(tool):
    """Report only lifecycle metadata. CLI arguments and output never enter the link."""
    import oggi
    if (os.environ.get("OGGI_AGENT_SESSION") == "1" or
            (tool not in oggi.NATIVE_PARSERS and tool not in oggi.TOOL_CLIS)):
        yield
        return
    try:
        workspace = Path.cwd().resolve()
    except OSError:
        yield
        return
    _notify(workspace, tool, "started")
    status = "failed"
    try:
        yield
        status = "completed"
    except SystemExit as exc:
        if exc.code in (None, 0):
            status = "completed"
        raise
    except KeyboardInterrupt:
        status = "cancelled"
        raise
    finally:
        _notify(workspace, tool, status)


def open_gui(workspace):
    workspace = workspace.expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Choose a workspace directory.")
    path = _root() / "open.json"
    request = {"path": str(workspace), "id": _target(workspace, False), "created": time.time()}
    _write(path, request)
    try:
        if sys.platform == "darwin":
            installed = Path("/Applications/oggi.app")
            if not installed.is_dir():
                installed = Path.home() / "Applications/oggi.app"
            target = [str(installed)] if installed.is_dir() else ["-b", "org.oggi.desktop"]
            subprocess.run(["/usr/bin/open", *target], check=True)
        else:
            command = "oggi-desktop.exe" if os.name == "nt" else "oggi-desktop"
            executable = Path(sys.prefix).parent / command
            if not executable.is_file():
                raise ValueError("Install the oggi desktop package to launch the GUI.")
            subprocess.Popen([str(executable), "--workspace", str(workspace)],
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, ValueError, subprocess.CalledProcessError):
        try:
            if _read(path) == request:
                path.unlink()
        except (ValueError, OSError):
            pass
        raise

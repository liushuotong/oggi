"""Cross-process write claims and private per-turn history of explicit text edits.

No workspace scan: shell commands and workflows reserve the project but their
arbitrary side effects are not treated as reversible editor operations.
"""
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
import difflib
import json
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
from uuid import NAMESPACE_URL, uuid4, uuid5

from .store import RuntimeStore


_current = ContextVar("oggi_edit_turn", default=None)
_CONFLICT = "文件冲突。另一个会话正在写入，请等它结束后重新检查文件。"
_CHANGED = "文件已被修改或移动。为保留后续改动，已停止操作。"


class Conflict(ValueError):
    pass


def _lock(stream, exclusive=True):
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            kind = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
            fcntl.flock(stream.fileno(), kind | fcntl.LOCK_NB)
    except OSError as exc:
        raise Conflict(_CONFLICT) from exc


class _Claims:
    def __init__(self, session=None):
        self.session = session
        self.id = uuid4().hex
        self.started = time.time_ns()
        self.stack = ExitStack()
        self.project = None
        self.exclusive = False
        self.files = set()
        self.blocked = False
        self.command_started = False

    def _open(self, name):
        target = self.folder / name
        if target.is_symlink():
            raise ValueError("Unsafe write lock.")
        return self.stack.enter_context(target.open("a+b"))

    def claim(self, root, path):
        if self.blocked:
            raise Conflict(_CONFLICT)
        if self.project is None:
            self.root = root
            self.folder = RuntimeStore(root).path.parent / "write-locks"
            if self.folder.is_symlink():
                raise ValueError("Unsafe lock folder.")
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.project = self._open("project")
            self.exclusive = path is None or os.name == "nt"
            _lock(self.project, self.exclusive)
        if root != self.root:
            raise Conflict("项目已切换，请重试。")
        if path is None:
            self.command_started = True
        if not self.exclusive:
            if path is None:
                # Unknown shell/plan targets require an exclusive workspace claim.
                # An unsuccessful flock upgrade can drop the shared claim. Fail closed.
                _lock(self.project)
                self.exclusive = True
            elif path not in self.files:
                _lock(self._open(uuid5(NAMESPACE_URL, path.as_uri()).hex))
                self.files.add(path)


@contextmanager
def turn(session):
    claims = _Claims(session)
    token = _current.set(claims)
    try:
        yield
    finally:
        _current.reset(token)
        claims.stack.close()


@contextmanager
def mutation(root, path=None):
    scope = _current.get()
    claims = scope or _Claims()
    try:
        claims.claim(Path(root).resolve(), path)
        yield claims
    except Conflict as exc:
        if not claims.blocked and scope and scope.session.desktop_activity:
            suffix = " · " + path.name if path else ""
            scope.session.emit("desktop_error", {"message": str(exc) + suffix})
        claims.blocked = True
        raise
    finally:
        if not scope:
            claims.stack.close()


@contextmanager
def _journal(root):
    # Use the existing user-private workspace store, never project-provided backups
    # or client-supplied contents to restore a file.
    with RuntimeStore(root)._db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS file_edits(
            id INTEGER PRIMARY KEY, session TEXT NOT NULL, turn TEXT NOT NULL,
            number INTEGER NOT NULL, path TEXT NOT NULL, original BLOB, final BLOB NOT NULL,
            before_version TEXT, version TEXT, mode INTEGER NOT NULL,
            updated_ns INTEGER NOT NULL, undone INTEGER NOT NULL DEFAULT 0,
            UNIQUE(session,turn,path))""")
        db.execute("CREATE INDEX IF NOT EXISTS file_edits_path ON file_edits(path,updated_ns)")
        yield db


def _version(path):
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(s.st_mode):
        raise Conflict(_CHANGED)
    return json.dumps([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns, s.st_mode])


@contextmanager
def record(root, path, before, data):
    """Save the first pre-image and last committed post-image of each file."""
    scope = _current.get()
    if not scope:
        yield
        return
    session = scope.session
    name = path.relative_to(root).as_posix()
    version = _version(path)
    with _journal(root) as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM file_edits WHERE path=? AND turn<>? AND updated_ns>? LIMIT 1",
                      (name, scope.id, scope.started)).fetchone():
            raise Conflict(_CHANGED)
        previous = db.execute("SELECT version FROM file_edits WHERE session=? AND turn=? AND path=?",
                              (session.session_id, scope.id, name)).fetchone()
        if previous and previous["version"] != version:
            raise Conflict(_CHANGED)
        # A shell or external editor may have changed this file since planning
        # began without leaving an entry in our journal.
        if not previous and version and not scope.command_started and path.stat().st_mtime_ns > scope.started:
            raise Conflict(_CHANGED)
        original = before.encode("utf-8") if before is not None else None
        if original == data:
            yield
            return
        mode = stat.S_IMODE(path.stat().st_mode) & 0o777 if version else 0o600
        db.execute("""INSERT INTO file_edits(session,turn,number,path,original,final,before_version,mode,updated_ns)
                    VALUES(?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(session,turn,path) DO UPDATE SET final=excluded.final""",
                   (session.session_id, scope.id, session.trace_turn, name, original, data,
                    version, mode, time.time_ns()))
        yield
        db.execute("UPDATE file_edits SET version=?,updated_ns=? WHERE session=? AND turn=? AND path=?",
                   (_version(path), time.time_ns(), session.session_id, scope.id, name))


def _diff(row):
    before = (row["original"] or b"").decode("utf-8")
    after = row["final"].decode("utf-8")
    name = row["path"]
    # Bound both SequenceMatcher's worst case and the amount of text sent to Electron.
    if max(len(before), len(after)) > 1_000_000 or before.count("\n") + after.count("\n") > 5000:
        i, limit = 0, min(len(before), len(after))
        while i+16384 <= limit and before[i:i+16384] == after[i:i+16384]:
            i += 16384
        while i < limit and before[i] == after[i]:
            i += 1
        start = max(0, i - 120)
        return {"diff": "@@ " + str(before.count("\n", 0, i)+1) + " @@\n" +
                "".join("-" + s + "\n" for s in before[start:i+16000].splitlines()) +
                "".join("+" + s + "\n" for s in after[start:i+16000].splitlines()), "truncated": True}
    lines = difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                 "a/"+name if row["original"] is not None else "/dev/null", "b/"+name)
    value = "".join(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n" for line in lines)
    return {"diff": value[:120000], "truncated": len(value)>120000}


def _through_unchanged_turns(db, row):
    """Follow only exact version links through hidden, net-zero editor turns.

    Keep the underlying journal intact, including older identical rewrites.
    A replacement by a user has no such link, even for identical content.
    """
    index, version = row["id"], row["version"]
    while version:
        link = db.execute("""SELECT id,version FROM file_edits
                             WHERE path=? AND id>? AND before_version=? AND undone=0
                               AND original=final ORDER BY id LIMIT 1""",
                          (row["path"], index, version)).fetchone()
        if not link:
            break
        index, version = link["id"], link["version"]
    return {**row, "version": version}


def _matches(path, row):
    try:
        if path.resolve(strict=True) != path or _version(path) != row["version"]:
            return False
        with path.open("rb") as src:
            if src.read(len(row["final"])+1) != row["final"]:
                return False
        return _version(path) == row["version"]
    except (OSError, RuntimeError, Conflict):
        return False


def _undo(root, db, row, path):
    if row["undone"] or not _matches(path, row):
        raise Conflict(_CHANGED)
    if row["original"] is None:
        # A newly-created file can disappear only while it is still the exact object
        # we installed. Its post-image remains available for historical inspection.
        path.unlink()
    else:
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(row["original"])
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(tmp, row["mode"] & 0o777)
            if not _matches(path, row):
                raise Conflict(_CHANGED)
            os.replace(tmp, path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        # Allow a second, earlier undo only for an unbroken chain of editor writes.
        db.execute("UPDATE file_edits SET version=? WHERE path=? AND version=? AND undone=0",
                   (_version(path), row["path"], row["before_version"]))
    db.execute("UPDATE file_edits SET undone=1,updated_ns=? WHERE id=?", (time.time_ns(), row["id"]))


def handle(session, data, *, busy=False):
    root = session.workspace.resolve()
    sid = session.session_id
    action = data.get("action", "list")
    reply = dict(session=sid, workspace=str(root), action=action, request=data.get("request"))
    try:
        if data.get("session") != sid or data.get("workspace") != str(root):
            raise ValueError("会话已切换，请重试。")
        if action not in ("list", "diff", "undo"):
            raise ValueError("未知操作。")
        with _journal(root) as db:
            if action != "list":
                if type(data.get("id")) is not int:
                    raise ValueError("无效的记录。")
                if action == "undo":
                    if busy:
                        raise ValueError("请在当前任务结束后撤销。")
                    session.permission_policy.require("execute", "undo_file", approved=True)
                    db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT * FROM file_edits WHERE session=? AND id=?
                                    AND (original IS NULL OR original<>final)""", (sid,data["id"])).fetchone()
                if not row:
                    raise ValueError("记录不存在。")
                session.permission_policy.require("read",row["path"])
                row = _through_unchanged_turns(db, row)
                path = root / row["path"]
                if not path.is_relative_to(root) or ".." in path.parts or ".oggi" in Path(row["path"]).parts:
                    raise ValueError("路径不可用。")
                if action == "undo":
                    with mutation(root,path):
                        _undo(root,db,row,path)
                    reply["restored"] = row["id"]
                else:
                    reply["detail"] = dict(id=row["id"], **_diff(row),
                                           current=not row["undone"] and _matches(path,row))
                    return reply
            reply["items"] = [dict(item) for item in db.execute("""
                SELECT id,number,turn,path,undone,original IS NULL AS created,updated_ns/1000000 AS updated
                FROM file_edits WHERE session=? AND (original IS NULL OR original<>final)
                ORDER BY number DESC, id DESC""",(sid,))]
    except (ValueError, OSError, RuntimeError, sqlite3.Error, OverflowError) as exc:
        reply["error"] = str(exc)
    return reply

"""Workspace-local durable events, messages, agents and goals."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
from uuid import NAMESPACE_URL, uuid4, uuid5


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
AGENT_LEASE_MS = 20000
_SCHEMA = """
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    session TEXT NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS events_session ON events(session, seq);
CREATE TABLE IF NOT EXISTS inbox (
    message_id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    sender TEXT NOT NULL,
    recipient TEXT NOT NULL,
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    created_ms INTEGER NOT NULL,
    read_ms INTEGER
);
CREATE INDEX IF NOT EXISTS inbox_recipient ON inbox(recipient, read_ms, created_ms);
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    task TEXT NOT NULL,
    status TEXT NOT NULL,
    report TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    attempt INTEGER NOT NULL DEFAULT 0,
    owner TEXT NOT NULL DEFAULT '',
    heartbeat_ms INTEGER NOT NULL DEFAULT 0,
    created_ms INTEGER NOT NULL,
    updated_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS agents_session ON agents(session, updated_ms);
CREATE TABLE IF NOT EXISTS goals (
    id TEXT PRIMARY KEY,
    session TEXT NOT NULL,
    objective TEXT NOT NULL,
    criterion TEXT NOT NULL,
    status TEXT NOT NULL,
    turn_limit INTEGER,
    turns INTEGER NOT NULL DEFAULT 0,
    machine_checks TEXT NOT NULL DEFAULT '[]',
    verdict TEXT NOT NULL DEFAULT '',
    created_ms INTEGER NOT NULL,
    updated_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS goals_session ON goals(session, updated_ms);
CREATE TABLE IF NOT EXISTS goal_reviews (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id TEXT NOT NULL,
    complete INTEGER NOT NULL,
    verdict TEXT NOT NULL,
    created_ms INTEGER NOT NULL
);
"""


def _now():
    return int(time.time() * 1000)


def _id(value, label="ID"):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise ValueError(f"Invalid {label}.")
    return value


def _text(value, label, limit, empty=False):
    if not isinstance(value, str) or len(value) > limit or not empty and not value.strip() or "\0" in value:
        raise ValueError(f"Invalid {label}.")
    return value


def _row(row):
    return dict(row) if row is not None else None


def _goal_row(row):
    item = _row(row)
    if item is not None:
        item["machine_checks"] = json.loads(item["machine_checks"])
    return item


class RuntimeStore:
    def __init__(self, workspace, path=None):
        workspace = Path(workspace).resolve()
        if path is None:
            root = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
            folder = uuid5(NAMESPACE_URL, workspace.as_uri()).hex
            path = root / "oggi" / "sessions" / folder / "runtime.sqlite3"
        self.path = Path(path)
        self.owner = uuid4().hex
        self._ready = False
        self._init_lock = threading.Lock()

    def _initialize(self):
        if self._ready:
            return
        with self._init_lock:
            if self._ready:
                return
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if self.path.is_symlink():
                raise ValueError("The runtime database must be a regular file.")
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
            with sqlite3.connect(self.path, timeout=3) as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(_SCHEMA)
                db.execute("BEGIN IMMEDIATE")
                columns = {row[1] for row in db.execute("PRAGMA table_info(agents)")}
                for name, definition in (("owner", "TEXT NOT NULL DEFAULT ''"),
                                         ("heartbeat_ms", "INTEGER NOT NULL DEFAULT 0")):
                    if name not in columns:
                        db.execute(f"ALTER TABLE agents ADD COLUMN {name} {definition}")
                goal_columns = {row[1] for row in db.execute("PRAGMA table_info(goals)")}
                if "machine_checks" not in goal_columns:
                    db.execute("ALTER TABLE goals ADD COLUMN machine_checks TEXT NOT NULL DEFAULT '[]'")
            self._ready = True

    @contextmanager
    def _db(self):
        self._initialize()
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=3000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def append(self, kind, payload, *, session="", event_id=None):
        kind = _id(kind, "event kind")
        session = _text(session, "session", 128, empty=True)
        if not isinstance(payload, dict):
            raise ValueError("Event payload must be an object.")
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(body) > 100000:
            raise ValueError("Event payload is too large.")
        event_id = _id(event_id or uuid4().hex, "event ID")
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO events(event_id,session,kind,payload,created_ms) VALUES(?,?,?,?,?)",
                       (event_id, session, kind, body, _now()))
            row = db.execute("SELECT * FROM events WHERE event_id=?", (event_id,)).fetchone()
        result = _row(row)
        if result["session"] != session or result["kind"] != kind or result["payload"] != body:
            raise ValueError("The event ID already belongs to a different event.")
        result["payload"] = json.loads(result["payload"])
        return result

    def events(self, *, after=0, session=None, limit=100):
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid event cursor.")
        where, args = "seq>?", [after]
        if session is not None:
            where += " AND session=?"
            args.append(_id(session, "session"))
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM events WHERE {where} ORDER BY seq LIMIT ?", (*args, limit)).fetchall()
        return [{**_row(row), "payload": json.loads(row["payload"])} for row in rows]

    def send(self, recipient, body, *, session, sender="user", kind="instruction", message_id=None):
        recipient = _id(recipient, "recipient")
        sender = _id(sender, "sender")
        session = _id(session, "session")
        kind = _id(kind, "message kind")
        body = _text(body, "message", 16000)
        message_id = _id(message_id or uuid4().hex, "message ID")
        values = (message_id, session, sender, recipient, kind, body, _now())
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO inbox(message_id,session,sender,recipient,kind,body,created_ms) VALUES(?,?,?,?,?,?,?)", values)
            row = db.execute("SELECT * FROM inbox WHERE message_id=?", (message_id,)).fetchone()
        result = _row(row)
        if tuple(result[key] for key in ("session", "sender", "recipient", "kind", "body")) != values[1:6]:
            raise ValueError("The message ID already belongs to a different message.")
        return result

    def inbox(self, recipient, *, unread_only=False, limit=100):
        recipient = _id(recipient, "recipient")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid inbox limit.")
        where = "recipient=?" + (" AND read_ms IS NULL" if unread_only else "")
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM inbox WHERE {where} ORDER BY created_ms DESC, message_id DESC LIMIT ?",
                              (recipient, limit)).fetchall()
        return [_row(row) for row in rows]

    def unread_count(self, recipient):
        with self._db() as db:
            return db.execute("SELECT count(*) FROM inbox WHERE recipient=? AND read_ms IS NULL",
                              (_id(recipient, "recipient"),)).fetchone()[0]

    def inbox_stats(self):
        with self._db() as db:
            rows = db.execute("""SELECT recipient, count(*) AS total, sum(read_ms IS NULL) AS unread,
                                 sum(kind='error') AS errors FROM inbox GROUP BY recipient""").fetchall()
        return {row["recipient"]: {k: row[k] for k in ("total", "unread", "errors")} for row in rows}

    def unread_counts(self):
        with self._db() as db:
            rows = db.execute("SELECT recipient, count(*) FROM inbox WHERE read_ms IS NULL GROUP BY recipient").fetchall()
        return {row[0]: row[1] for row in rows}

    def ack_all(self, recipient):
        with self._db() as db:
            cur = db.execute("UPDATE inbox SET read_ms=? WHERE recipient=? AND read_ms IS NULL",
                             (_now(), _id(recipient, "recipient")))
        return cur.rowcount

    def ack(self, message_ids, recipient):
        if not isinstance(message_ids, (list, tuple)) or len(message_ids) > 500:
            raise ValueError("Invalid message list.")
        ids = [_id(value, "message ID") for value in dict.fromkeys(message_ids)]
        if not ids:
            return 0
        marks = ",".join("?" for _ in ids)
        with self._db() as db:
            cur = db.execute(f"UPDATE inbox SET read_ms=? WHERE recipient=? AND read_ms IS NULL AND message_id IN ({marks})",
                             (_now(), _id(recipient, "recipient"), *ids))
        return cur.rowcount

    def sync(self, *, after=0, recipient, limit=100, include_messages=True):
        recipient = _id(recipient, "recipient")
        if type(after) is not int or after < 0 or type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid event cursor.")
        with self._db() as db:
            rows = db.execute("SELECT * FROM events WHERE seq>? AND session=? ORDER BY seq LIMIT ?",
                              (after, recipient, limit)).fetchall()
            unread = db.execute("SELECT count(*) FROM inbox WHERE recipient=? AND read_ms IS NULL",
                                (recipient,)).fetchone()[0]
            current_goal = db.execute(
                "SELECT id, status, turns, turn_limit, updated_ms FROM goals "
                "WHERE status IN ('active','blocked','reviewing') ORDER BY updated_ms DESC LIMIT 1"
            ).fetchone()
            messages = None
            if include_messages:
                messages = [_row(row) for row in db.execute(
                    "SELECT * FROM inbox WHERE recipient=? AND read_ms IS NULL ORDER BY created_ms DESC, message_id DESC LIMIT ?",
                    (recipient, 100)).fetchall()]
        events = [{**_row(row), "payload": json.loads(row["payload"])} for row in rows]
        result = {"events": events, "cursor": events[-1]["seq"] if events else after, "unread": unread,
                  "project_goal": _row(current_goal)}
        if include_messages:
            result["messages"] = messages
        return result

    def get_metadata(self, key, default=None):
        key = _id(key, "metadata key")
        with self._db() as db:
            row = db.execute("SELECT value FROM metadata WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_metadata(self, key, value):
        key = _id(key, "metadata key")
        body = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if len(body) > 100000:
            raise ValueError("Metadata is too large.")
        with self._db() as db:
            db.execute("INSERT INTO metadata(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, body))
        return value

    def create_agent(self, task, *, session, agent_id=None):
        task = _text(task, "agent task", 8000)
        session = _id(session, "session")
        agent_id = _id(agent_id or "agent-" + uuid4().hex, "agent ID")
        now = _now()
        with self._db() as db:
            db.execute("INSERT INTO agents(id,session,task,status,owner,heartbeat_ms,created_ms,updated_ms) VALUES(?,?,?,?,?,?,?,?)",
                       (agent_id, session, task, "queued", self.owner, now, now, now))
        return self.agent(agent_id)

    def agent(self, agent_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM agents WHERE id=?", (_id(agent_id, "agent ID"),)).fetchone()
        if row is None:
            raise ValueError("Subagent not found.")
        return _row(row)

    def update_agent(self, agent_id, *, status, report=None, error=None, increment=False):
        if status not in {"queued", "running", "paused", "completed", "failed"}:
            raise ValueError("Invalid subagent status.")
        assignments, values = ["status=?"], [status]
        if report is not None:
            assignments.append("report=?")
            values.append(_text(report, "agent report", 12000, empty=True))
        if error is not None:
            assignments.append("error=?")
            values.append(_text(error, "agent error", 2000, empty=True))
        if increment:
            assignments.append("attempt=attempt+1")
        now = _now()
        if status in {"queued", "running"}:
            assignments.extend(("owner=?", "heartbeat_ms=?"))
            values.extend((self.owner, now))
        else:
            assignments.extend(("owner=''", "heartbeat_ms=0"))
        assignments.append("updated_ms=?")
        values.extend((now, _id(agent_id, "agent ID")))
        with self._db() as db:
            if status == "queued":
                values.append(self.owner)
                cur = db.execute(f"UPDATE agents SET {','.join(assignments)} WHERE id=? AND (owner=? OR owner='')", values)
            else:
                values.append(self.owner)
                cur = db.execute(f"UPDATE agents SET {','.join(assignments)} WHERE id=? AND owner=?", values)
            if cur.rowcount != 1:
                raise ValueError("Subagent lease changed before status update.")
        return self.agent(agent_id)

    def complete_agent(self, agent_id, report, *, session, inbox_ids):
        agent_id = _id(agent_id, "agent ID")
        session = _id(session, "session")
        report = _text(report, "agent report", 12000)
        if not isinstance(inbox_ids, (list, tuple)) or len(inbox_ids) > 500:
            raise ValueError("Invalid inbox receipt list.")
        ids = [_id(value, "message ID") for value in dict.fromkeys(inbox_ids)]
        now = _now()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT status,owner FROM agents WHERE id=? AND session=?", (agent_id, session)).fetchone()
            if current is None or current["status"] != "running" or current["owner"] != self.owner:
                raise ValueError("Subagent lease changed before report commit.")
            db.execute("UPDATE agents SET status='completed',report=?,error='',owner='',heartbeat_ms=0,updated_ms=? WHERE id=?",
                       (report, now, agent_id))
            db.execute("INSERT INTO inbox(message_id,session,sender,recipient,kind,body,created_ms) VALUES(?,?,?,?,?,?,?)",
                       (uuid4().hex, session, agent_id, session, "report", report, now))
            if ids:
                marks = ",".join("?" for _ in ids)
                db.execute(f"UPDATE inbox SET read_ms=? WHERE recipient=? AND session=? AND read_ms IS NULL AND message_id IN ({marks})",
                           (now, agent_id, session, *ids))
        return self.agent(agent_id)

    def agents(self, *, session=None, limit=100):
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("Invalid agent limit.")
        where, args = ("session=?", [_id(session, "session")]) if session else ("1=1", [])
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM agents WHERE {where} ORDER BY updated_ms DESC LIMIT ?", (*args, limit)).fetchall()
        return [_row(row) for row in rows]

    def heartbeat_agent(self, agent_id, *, now=None):
        stamp = _now() if now is None else now
        if type(stamp) is not int or stamp < 0:
            raise ValueError("Invalid heartbeat.")
        with self._db() as db:
            cur = db.execute("UPDATE agents SET heartbeat_ms=? WHERE id=? AND owner=? AND status IN ('queued','running')",
                             (stamp, _id(agent_id, "agent ID"), self.owner))
        return cur.rowcount == 1

    def recover_agents(self, *, now=None, lease_ms=AGENT_LEASE_MS):
        stamp = _now() if now is None else now
        if type(stamp) is not int or type(lease_ms) is not int or lease_ms < 1000:
            raise ValueError("Invalid agent lease.")
        with self._db() as db:
            stale = db.execute(
                "SELECT count(*) FROM agents WHERE status IN ('queued','running') "
                "AND (owner='' OR heartbeat_ms=0 OR heartbeat_ms<=?)", (stamp - lease_ms,)).fetchone()[0]
            if not stale:
                return 0
            cur = db.execute("UPDATE agents SET status='paused',error=?,owner='',heartbeat_ms=0,updated_ms=? "
                             "WHERE status IN ('queued','running') AND (owner='' OR heartbeat_ms=0 OR heartbeat_ms<=?)",
                             ("进程失联，等待恢复", stamp, stamp - lease_ms))
            return cur.rowcount

    @staticmethod
    def _check_goal_slot(db, exclude=""):
        # This database belongs to one workspace. The session identifies the creator.
        if db.execute("SELECT 1 FROM goals WHERE id<>? AND status IN ('active','reviewing','blocked') LIMIT 1",
                      (exclude,)).fetchone():
            raise ValueError("当前项目已有目标，请先暂停或完成验收。")

    def create_goal(self, objective, criterion, *, session, turn_limit=None, goal_id=None, machine_checks=None):
        objective = _text(objective, "goal objective", 8000)
        criterion = _text(criterion, "completion criterion", 8000)
        session = _id(session, "session")
        if turn_limit is not None and (type(turn_limit) is not int or not 1 <= turn_limit <= 100000):
            raise ValueError("轮数上限须为 1 至 100000 的整数。")
        if machine_checks is not None and not isinstance(machine_checks, list):
            raise ValueError("Invalid goal machine checks.")
        goal_id = _id(goal_id or "goal-" + uuid4().hex, "goal ID")
        now = _now()
        checks = json.dumps(machine_checks or [], ensure_ascii=False, separators=(",", ":"))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check_goal_slot(db)
            db.execute("INSERT INTO goals(id,session,objective,criterion,status,turn_limit,machine_checks,created_ms,updated_ms) VALUES(?,?,?,?,?,?,?,?,?)",
                       (goal_id, session, objective, criterion, "active", turn_limit, checks, now, now))
        return self.goal(goal_id)

    def goal(self, goal_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM goals WHERE id=?", (_id(goal_id, "goal ID"),)).fetchone()
        if row is None:
            raise ValueError("当前项目中找不到此目标。")
        return _goal_row(row)

    def goals(self, *, session=None, limit=100):
        where, args = ("session=?", [_id(session, "session")]) if session else ("1=1", [])
        with self._db() as db:
            rows = db.execute(f"SELECT * FROM goals WHERE {where} "
                              "ORDER BY status IN ('active','reviewing','blocked') DESC, updated_ms DESC LIMIT ?",
                              (*args, limit)).fetchall()
        return [_goal_row(row) for row in rows]

    def tick_goal(self, goal_id):
        with self._db() as db:
            db.execute("""UPDATE goals SET turns=turns+1, updated_ms=?,
                          status=CASE WHEN turns+1>=turn_limit THEN 'blocked' ELSE 'active' END
                          WHERE id=? AND status='active'""", (_now(), goal_id))

    def update_goal(self, goal_id, **fields):
        allowed = {"status", "turn_limit", "turns", "verdict", "machine_checks"}
        if not fields or fields.keys() - allowed:
            raise ValueError("Invalid goal update.")
        if "status" in fields and fields["status"] not in {"active", "paused", "blocked", "reviewing", "complete"}:
            raise ValueError("Invalid goal status.")
        if "machine_checks" in fields:
            if not isinstance(fields["machine_checks"], list):
                raise ValueError("Invalid goal machine checks.")
            fields["machine_checks"] = json.dumps(fields["machine_checks"], ensure_ascii=False, separators=(",", ":"))
        assignments = ",".join(f"{key}=?" for key in fields)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if fields.get("status") in {"active", "reviewing"}:
                self._check_goal_slot(db, goal_id)
            db.execute(f"UPDATE goals SET {assignments},updated_ms=? WHERE id=?",
                       (*fields.values(), _now(), _id(goal_id, "goal ID")))
        return self.goal(goal_id)

    def add_goal_review(self, goal_id, complete, verdict):
        if type(complete) is not bool:
            raise ValueError("Invalid goal verdict.")
        verdict = _text(verdict, "goal verdict", 24000)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT status FROM goals WHERE id=?", (goal_id,)).fetchone()
            if not current or current["status"] != "reviewing":
                raise ValueError("目标已退出验收，请重新检查。")
            db.execute("INSERT INTO goal_reviews(goal_id,complete,verdict,created_ms) VALUES(?,?,?,?)",
                       (_id(goal_id, "goal ID"), int(complete), verdict, _now()))
            db.execute("UPDATE goals SET status=?,verdict=?,updated_ms=? WHERE id=?",
                       ("complete" if complete else "active", verdict, _now(), goal_id))
        return self.goal(goal_id)

    def goal_reviews(self, goal_id, limit=20):
        with self._db() as db:
            rows = db.execute("SELECT * FROM goal_reviews WHERE goal_id=? ORDER BY seq DESC LIMIT ?",
                              (_id(goal_id, "goal ID"), limit)).fetchall()
        result = []
        for row in rows:
            item = _row(row)
            item["verdict"] = json.loads(item["verdict"])
            item["complete"] = bool(item["complete"])
            result.append(item)
        return result

    def recover_goals(self):
        with self._db() as db:
            cur = db.execute("UPDATE goals SET status=CASE WHEN turns>=turn_limit THEN 'blocked' ELSE 'active' END,updated_ms=? WHERE status='reviewing'", (_now(),))
        return cur.rowcount

"""Local UTC+8 accounting for tagged model requests. Never log payloads or errors."""
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import time

_ZONE = timezone(timedelta(hours=8))
_CURRENT = ContextVar("oggi_usage_attempt", default=None)
_SCHEMA = """CREATE TABLE IF NOT EXISTS requests (
    time TEXT NOT NULL, session TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
    success INTEGER NOT NULL, input INTEGER, output INTEGER, cached INTEGER, uncached INTEGER,
    latency_ms INTEGER NOT NULL, purpose TEXT, turn INTEGER, started_ms INTEGER)"""
_TOTALS = """count(*) AS requests, coalesce(sum(success),0) AS success,
    sum(input) AS input, sum(output) AS output, sum(cached) AS cached, sum(uncached) AS uncached,
    cast(round(avg(latency_ms)) as integer) AS latency_ms,
    count(coalesce(input,output,cached,uncached)) AS reported"""


def _file():
    home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return home / "oggi" / "usage.sqlite3"


def _now():
    return datetime.now(_ZONE)


def _session(value):
    return sha256(value.encode()).hexdigest()


def _label(value, secret):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@+-]{0,95}", value):
        return "unknown"
    if (secret and secret in value) or re.search(r"sk-|gh[pousr]_|github_pat_|^eyJ|[A-Za-z0-9]{40,}", value, re.I):
        return "unknown"
    return value


def _number(value):
    return value if type(value) is int and 0 <= value <= 10**12 else None


def _purpose(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,23}", value) else "chat"


def tokens(total, output, cached=None, uncached=None):
    """Keep a provider's unknown counters distinct from explicit zeroes."""
    current = _CURRENT.get()
    if current is None:
        return
    total, output, cached, uncached = map(_number, (total, output, cached, uncached))
    if total is None and cached is not None and uncached is not None:
        total = cached + uncached
    if total is not None:
        if cached is not None and cached > total:
            cached = None
        if uncached is not None and uncached > total:
            uncached = None
        if cached is not None and uncached is None:
            uncached = total - cached
        if uncached is not None and cached is None:
            cached = total - uncached
        if cached is not None and uncached is not None and cached + uncached != total:
            cached = uncached = None
    current["tokens"] = (total, output, cached, uncached)


def separate_tokens(fresh, output, hit, written):
    """Anthropic and pi report fresh input separately from cache reads and writes."""
    fresh, hit, written = map(_number, (fresh, hit, written))
    miss = fresh + (written or 0) if fresh is not None else None
    total = miss + (hit or 0) if miss is not None else None
    tokens(total, output, hit, miss if hit is not None else None)


def _finish(current, success):
    # Providers may send several cumulative snapshots for one attempt.
    # Charge the final snapshot once, before touching the optional journal.
    bucket = _MEASURED.get()
    if bucket is not None:
        bucket.record(*current["tokens"][:2])
    elapsed = round((time.monotonic() - current["start"]) * 1000)
    rowid = None
    try:
        file = _file()
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if file.is_symlink():
            return
        try:
            os.close(os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            pass
        with closing(sqlite3.connect(file, timeout=0.5)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(_SCHEMA)
            columns = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
            for name, datatype in (("purpose", "TEXT"), ("turn", "INTEGER"), ("started_ms", "INTEGER")):
                if name not in columns:
                    db.execute(f"ALTER TABLE requests ADD COLUMN {name} {datatype}")
            db.execute("CREATE INDEX IF NOT EXISTS requests_session ON requests(session)")
            rowid = db.execute("INSERT INTO requests "
                       "(time,session,provider,model,success,input,output,cached,uncached,latency_ms,purpose,turn,started_ms) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (current["time"], *current["labels"], int(success), *current["tokens"],
                        elapsed, current["purpose"], current["turn"], current["started_ms"])).lastrowid
    except (OSError, sqlite3.Error):
        # Usage accounting must never cause a failed turn or a model retry.
        rowid = None
    observer = current.get("observer")
    if observer:
        try:
            total, output, hit, miss = current["tokens"]
            observer(current["session_id"], {"kind": "request", "id": f"request-{rowid}" if rowid else None,
                     "at": current["started_ms"], "turn": current["turn"], "provider": current["labels"][1],
                     "model": current["labels"][2], "purpose": current["purpose"],
                     "status": "completed" if success else "failed", "input": total, "output_tokens": output,
                     "hit": hit, "miss": miss, "elapsed_ms": elapsed})
        except Exception:
            pass


def retry():
    """The HTTP worker is about to retry a rejected streaming request."""
    current = _CURRENT.get()
    if current is not None:
        _finish(current, False)
        current["finished"] = True
        _check_retry()
        current.update(start=time.monotonic(), time=_now().strftime("%Y-%m-%d %H:%M:%S"),
                       started_ms=int(time.time()*1000), tokens=(None,)*4, finished=False)


@contextmanager
def attempt(name, model, api, cancel):
    _check_retry()
    api = api or {}
    context = getattr(cancel, "oggi_usage_context", None)
    session, turn, observer = context() if context else (getattr(cancel, "oggi_session_id", None), None, None)
    sid = api.get("session_id") or session
    if not isinstance(sid, str) or not sid:
        yield
        return
    key = api.get("api_key")
    labels = (_session(sid), _label(name, key), _label(model, key))
    current = dict(labels=labels, start=time.monotonic(), time=_now().strftime("%Y-%m-%d %H:%M:%S"),
                   tokens=(None,)*4, purpose=_purpose(api.get("purpose")), session_id=sid,
                   turn=turn if sid==session else None, observer=observer if sid==session else None,
                   started_ms=int(time.time()*1000))
    token = _CURRENT.set(current)
    success = False
    try:
        yield
        success = True
    finally:
        _CURRENT.reset(token)
        if not current.get("finished"):
            _finish(current, success)


def last_input(session_id, model, provider):
    """Read only input usage for this chat and model, including after a restart."""
    file = _file()
    if not file.is_file() or file.is_symlink() or not model:
        return None
    try:
        with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro",uri=True,timeout=.2)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(requests)")}
            purpose = "AND coalesce(purpose,'chat')='chat' " if "purpose" in columns else ""
            row=db.execute("SELECT input FROM requests WHERE session=? AND model=? AND provider=? AND success=1 "
                           + purpose +
                           "AND input IS NOT NULL ORDER BY rowid DESC LIMIT 1",
                           (_session(session_id), model, provider)).fetchone()
        return _number(row[0]) if row else None
    except (sqlite3.Error,OSError):
        return None


_SESSION_TOTALS_SQL = (
    "SELECT count(*) AS requests, "
    "coalesce(sum(CASE WHEN cached IS NOT NULL AND uncached IS NOT NULL THEN cached END),0) AS hit, "
    "coalesce(sum(CASE WHEN cached IS NOT NULL AND uncached IS NOT NULL THEN uncached END),0) AS miss, "
    "count(CASE WHEN cached IS NOT NULL AND uncached IS NOT NULL THEN 1 END) AS measured "
    "FROM requests WHERE session=?"
)
_COLUMNS_CACHE = {}


def _columns(db, file):
    key = (str(file), file.stat().st_ino)
    columns = _COLUMNS_CACHE.get(key)
    if columns is None:
        columns = {row[0] for row in db.execute("PRAGMA table_info(requests)")}
        if len(_COLUMNS_CACHE) >= 8:
            _COLUMNS_CACHE.clear()
        _COLUMNS_CACHE[key] = columns
    return columns


def session_totals(session_id):
    """Return only the session cache totals without fetching request rows."""
    file = _file()
    if not file.is_file() or file.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro", uri=True, timeout=.5)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(_SESSION_TOTALS_SQL, (_session(session_id),)).fetchone()
            return dict(row) if row is not None else None
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return None


def session_activity(session_id, limit=400):
    """Read measured usage and request rows from the durable accounting log."""
    file = _file()
    if not file.is_file() or file.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(file.resolve().as_uri()+"?mode=ro", uri=True, timeout=.5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            columns = _columns(db, file)
            extras = ", ".join(name if name in columns else f"NULL AS {name}"
                               for name in ("purpose", "turn", "started_ms"))
            session = _session(session_id)
            totals = db.execute(_SESSION_TOTALS_SQL, (session,)).fetchone()
            rows = db.execute("SELECT rowid,time,provider,model,success,input,output,cached,uncached,latency_ms,"+extras+
                              " FROM requests WHERE session=? ORDER BY rowid DESC LIMIT ?", (session,limit)).fetchall()
            records = []
            for row in reversed(rows):
                at = row["started_ms"] or int(datetime.fromisoformat(row["time"]).replace(tzinfo=_ZONE).timestamp()*1000)
                records.append(dict(kind="request", id=f"request-{row['rowid']}", at=at, turn=row["turn"] or 0,
                    provider=row["provider"], model=row["model"], purpose=row["purpose"] or "chat",
                    status="completed" if row["success"] else "failed", input=row["input"], output_tokens=row["output"],
                    hit=row["cached"], miss=row["uncached"], elapsed_ms=row["latency_ms"]))
            return dict(totals), records
    except (sqlite3.Error, OSError, ValueError, TypeError):
        return None


def report(session, name="session"):
    """Sum available tokens only. Latency is the mean over all attempts."""
    filters = json.loads(name) if name.startswith("{") else {"period": name}
    period = filters.get("period", "all")
    conditions, params = [], []
    today = _now().date()
    start = today - timedelta(days=364+today.weekday())
    for field in ("provider", "model"):
        if filters.get(field):
            conditions.append(field+"=?")
            params.append(filters[field])
    scope = (conditions.copy(), params.copy())
    if period == "session":
        conditions.append("session=?")
        params.append(_session(session.session_id))
    elif period in ("today", "7", "30"):
        days = 1 if period == "today" else int(period)
        conditions.append("time>=?")
        params.append((today - timedelta(days=days-1)).isoformat())
    elif period == "dates":
        first, last = (datetime.strptime(filters[k], "%Y-%m-%d").date() for k in ("from","to"))
        if last < first:
            raise ValueError("Invalid date range")
        conditions.append("time>=? AND time<?")
        params.extend((first.isoformat(), (last+timedelta(days=1)).isoformat()))
    elif period != "all":
        raise ValueError("Unknown usage period.")
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    result = {"calendar": [(start+timedelta(days=i)).isoformat() for i in range((today-start).days+1)],
              "provider_names": [], "model_names": [], "heatmap": []}
    file = _file()
    if file.is_symlink():
        raise ValueError("Usage database must be a regular file.")
    if not file.exists() or not file.stat().st_size:
        return dict(**result, totals=dict(requests=0, success=0, reported=0, input=None, output=None,
                                cached=None, uncached=None, latency_ms=None),
                    providers=[], models=[], days=[], recent=[])
    with closing(sqlite3.connect(file.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")

        def rows(fields, suffix=""):
            return [dict(row) for row in db.execute("SELECT "+fields+" FROM requests"+where+suffix, params)]

        def grouped(column, order="requests DESC, name"):
            return rows(column+" AS name, "+_TOTALS, " GROUP BY name ORDER BY "+order)

        result["provider_names"] = [r[0] for r in db.execute("SELECT DISTINCT provider FROM requests ORDER BY provider")]
        provider = filters.get("provider")
        result["model_names"] = [r[0] for r in db.execute("SELECT DISTINCT model FROM requests"+
            (" WHERE provider=?" if provider else "")+" ORDER BY model", (provider,) if provider else ())]
        recent = rows("time, provider, model, success, input, output, cached, uncached, latency_ms",
                      " ORDER BY time DESC, rowid DESC LIMIT 100")
        for row in recent:
            row["success"] = bool(row["success"])
        result.update(totals=rows(_TOTALS)[0], providers=grouped("provider"), models=grouped("model"),
                      days=grouped("substr(time,1,10)", "name"), recent=recent)
        # Date selection scopes totals and rows; keep the year visible for navigation.
        if period != "session":
            conditions, params = scope
        conditions.append("time>=?")
        params.append(start.isoformat())
        where = " WHERE " + " AND ".join(conditions)
        result["heatmap"] = grouped("substr(time,1,10)", "name")
        return result


_MEASURED = ContextVar("research_usage",default=None)


class _Counts(list):
    """Keep the [input, output] interface and account for transport retries."""
    def __init__(self, before_retry):
        super().__init__()
        self.before_retry = before_retry
        self.attempts = self.unknown = 0

    def record(self, total, output):
        self.attempts += 1
        if total is None or output is None:
            self.unknown += 1
        if total is not None or output is not None:
            if not self:
                self.extend((0, 0))
            self[0] += total or 0
            self[1] += output or 0


def _check_retry():
    bucket = _MEASURED.get()
    if bucket is not None and bucket.attempts and bucket.before_retry:
        bucket.before_retry(sum(bucket), bucket.unknown)


def guarded_retry():
    bucket = _MEASURED.get()
    return bucket is not None and bucket.before_retry is not None


def measured(fn,*args,before_retry=None):
    """Collect attempts for this call, isolated from other calls in the same session."""
    counts=_Counts(before_retry)
    token=_MEASURED.set(counts)
    try:
        return fn(*args),counts,None
    except Exception as exc:
        return None,counts,exc
    finally:
        _MEASURED.reset(token)

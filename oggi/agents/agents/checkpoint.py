"""Private, per-workspace conversations and explicit portable checkpoints."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import NAMESPACE_URL, uuid4, uuid5

from ..analysis_dag.plan import validate


def location(session):
    return session.workspace / ".oggi" / "session.json"


def store():
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "oggi" / "sessions"


def folder(workspace):
    # A fixed-length directory key handles long paths and private project names.
    return store() / uuid5(NAMESPACE_URL, workspace.resolve().as_uri()).hex


def _path(workspace, key):
    if key == "saved":
        return workspace / ".oggi" / "session.json"
    if not re.fullmatch("[0-9a-f]{32}", key):
        raise ValueError("Invalid conversation ID.")
    return folder(workspace) / (key + ".json")


def title(history):
    fallback = ""
    for message in history:
        if message["role"] != "user":
            continue
        text = " ".join(message["content"].split())
        if not text or text.split()[0] in {"/login", "/provider", "/account", "/model", "/api", "/logout"}:
            continue
        if not text.startswith("/"):
            return text[:100]
        if text.startswith(("/plan ", "/workflow ")):
            return text.split(" ", 1)[1][:100]
        fallback = fallback or text[:100]
    return fallback or "Untitled conversation"


def _write(path, record):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    out = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    temp = Path(out.name)
    try:
        with out:
            # A small first line lets the picker read metadata without parsing the transcript.
            summary = {k: record[k] for k in ("workspace", "title", "messages", "draft", "session_id")}
            out.write('{"summary":' + json.dumps(summary, ensure_ascii=False) + ',\n')
            out.write(json.dumps(record, ensure_ascii=False)[1:])
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def save(session, *, automatic=False):
    key = getattr(session, "session_id", None) or uuid4().hex
    path = _path(session.workspace, key) if automatic else location(session)
    if not automatic and path.exists() and not (session.history or session.steps or session.result):
        raise ValueError("This chat is empty. The existing manual checkpoint was left unchanged.")
    record = {"version": 1, "workspace": str(session.workspace.resolve()), "history": session.history,
              "steps": session.steps, "result": session.result, "draft_requests": session.draft_requests,
              "plan_mode": session.plan_mode, "last_reply": session.last_reply, "session_id": key,
              "title": title(session.history), "messages": len(session.history), "draft": len(session.steps)}
    if getattr(session, "conversation_title", ""):
        record["title"] = session.conversation_title
    return _write(path, record)


def autosave(session):
    if not (session.history or session.steps or session.result or session.last_reply):
        return
    try:
        save(session, automatic=True)
    except (OSError, ValueError, TypeError) as exc:
        session.notice(f"Could not save this conversation locally: {exc}. Use /save to retry in the workspace.")


def _summary(path):
    with path.open(encoding="utf-8") as src:
        header = src.readline(32768)
        if header.startswith('{"summary":') and header.endswith(',\n'):
            return json.loads(header[:-2] + "}")["summary"]
        src.seek(0)
        data = json.load(src)
    return {"workspace": data["workspace"], "title": title(data["history"]),
            "messages": len(data["history"]), "draft": len(data["steps"])}


def choices(workspace, current=""):
    workspace = workspace.resolve()
    paths = list(folder(workspace).glob("*.json"))
    manual = _path(workspace, "saved")
    if manual.is_file():
        paths.append(manual)
    rows = []
    invalid = 0
    for path in paths:
        key = "saved" if path == manual else path.stem
        try:
            if path.is_symlink() or path != _path(workspace, key):
                continue
            meta = _summary(path)
            if meta["workspace"] != str(workspace):
                continue
            if key == "saved" and not meta["messages"] and not meta["draft"]:
                if not json.loads(path.read_text(encoding="utf-8")).get("result"):
                    continue
            stamp = path.stat().st_mtime
            date = datetime.fromtimestamp(stamp, timezone(timedelta(hours=8)))
            rows.append({"id": key, "title": " ".join(meta["title"].split())[:100],
                         "time": date.strftime("%Y-%m-%d %H:%M"), "mtime": stamp,
                         "messages": int(meta["messages"]), "draft": int(meta["draft"]),
                         "current": current == key})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
            invalid += 1
    rows.sort(key=lambda row: row["mtime"], reverse=True)
    return {"path": str(workspace), "chats": rows, "skipped": invalid}


def recent_workspaces(limit=10):
    recent = []
    for directory in store().glob("*"):
        try:
            latest = max(directory.glob("*.json"), key=lambda p: p.stat().st_mtime)
            workspace = Path(_summary(latest)["workspace"])
            if workspace.is_absolute() and workspace.is_dir() and directory == folder(workspace):
                recent.append((latest.stat().st_mtime, workspace))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return [p for _, p in sorted(recent, reverse=True)[:limit]]


def read(workspace, key):
    path = _path(workspace, key)
    if path.is_symlink():
        raise ValueError("Use a regular conversation file.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("version") != 1 or data.get("workspace") != str(workspace.resolve()):
        raise ValueError("This checkpoint belongs to another workspace or version.")
    if key != "saved" and data.get("session_id") != key:
        raise ValueError("Conversation ID does not match this file.")
    if not isinstance(data.get("steps"), list):
        raise ValueError("Invalid saved draft.")
    data["steps"] = validate(data["steps"]) if data["steps"] else []
    history = data.get("history")
    if not isinstance(history, list) or any(not isinstance(m, dict) or m.get("role") not in ("user", "assistant")
            or not isinstance(m.get("content"), str) for m in history):
        raise ValueError("Invalid checkpoint history.")
    requests = data.get("draft_requests", [])
    if not isinstance(requests, list) or not all(isinstance(x, str) for x in requests):
        raise ValueError("Invalid checkpoint research request.")
    if not isinstance(data.get("last_reply", ""), str) or not isinstance(data.get("plan_mode", False), bool):
        raise ValueError("Invalid saved planning state.")
    result = data.get("result")
    if result is not None and (not isinstance(result, dict)
                               or not isinstance(result.get("manifest"), str)
                               or not isinstance(result.get("steps"), list)):
        raise ValueError("Invalid saved result.")
    return data


def switch(session, workspace, key):
    """Validate the destination before replacing any active state."""
    if session.run_state[1] == "running":
        raise ValueError("Wait for the current run to finish before switching conversations.")
    workspace = workspace.resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("Choose a workspace directory.")
    data = {} if key == "new" else read(workspace, key)
    session.reset_context()
    session.session_id = uuid4().hex if key in ("new", "saved") else key
    if isinstance(data.get("title"), str):
        session.conversation_title = data["title"]
    session.workspace = workspace
    session.workspace_states.clear()
    session.plan_mode = data.get("plan_mode", False)
    session.last_reply = data.get("last_reply", "")
    session.draft_requests = data.get("draft_requests", [])[-4:]
    session.steps = data.get("steps", [])
    session.history = data.get("history", [])
    session.result = data.get("result")
    session.run_steps = []
    session.run_state = ("", "")
    if session.result and session.result.get("manifest"):
        session.run_state = (Path(session.result["manifest"]).parent.name, session.result.get("status", ""))
    session.emit("transcript_reset", {"conversation": True, "new_chat": key == "new"})
    for msg in session.history:
        session.emit("transcript_delta", {"restored": True, "item": {
            "role": "user" if msg["role"] == "user" else "agent", "text": msg["content"],
            "item_type": "message" if msg["role"] == "user" else "markdown"}})
    session.snapshot()
    session.notice("New conversation" if key == "new" else "Resumed · " + title(session.history))

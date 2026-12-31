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
    if not automatic and path.exists() and not (session.history or session.steps or session.result or getattr(session,"design",None)):
        raise ValueError("This chat is empty. The existing manual checkpoint was left unchanged.")
    record = {"version": 1, "workspace": str(session.workspace.resolve()), "history": session.history,
              "steps": session.steps, "result": session.result, "draft_requests": session.draft_requests,
              "plan_mode": session.plan_mode, "last_reply": session.last_reply, "session_id": key,
              "review_id": getattr(session, "review_id", None), "review_number": getattr(session, "review_number", 0),
              "title": title(session.history), "messages": len(session.history), "draft": len(session.steps)}
    if automatic and getattr(session, "input_references", None):
        record["input_references"] = session.input_references
    if automatic and getattr(session,"local_checks",None):
        record["local_checks"]=session.local_checks[-100:]
        if not session.history:
            item=session.local_checks[0]
            record["title"]=item["label"]+" · "+item["action"]
    if automatic and getattr(session, "thinking_records", None):
        record["display_activity"] = list(session.thinking_records)
    if getattr(session, "trace", None):
        record["trajectory"] = session.trajectory_records()
        record["trajectory_usage"] = session.request_usage()
    compact = getattr(getattr(session, "model_context", None), "compaction", None)
    if compact:
        record["compaction"] = compact
    if getattr(session, "design", None):
        record["design"] = session.design
    if getattr(session, "conversation_title", ""):
        record["title"] = session.conversation_title
    return _write(path, record)


def autosave(session):
    if not (session.history or session.steps or session.result or session.last_reply or getattr(session, "design", None) or getattr(session,"local_checks",None)):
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
    from .chat_titles import lookup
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
                if not any(json.loads(path.read_text(encoding="utf-8")).get(k) for k in ("result", "design")):
                    continue
            stamp = path.stat().st_mtime
            date = datetime.fromtimestamp(stamp, timezone(timedelta(hours=8)))
            rows.append({"id": key, "title": lookup(workspace,key," ".join(meta["title"].split())[:100]),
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
    if data.get("review_id") is not None and not isinstance(data.get("review_id"), str):
        raise ValueError("Invalid saved plan review token.")
    result = data.get("result")
    if result is not None and (not isinstance(result, dict)
                               or not isinstance(result.get("manifest"), str)
                               or not isinstance(result.get("steps"), list)):
        raise ValueError("Invalid saved result.")
    if "design" in data:
        from .family_design import validate as validate_design
        value = data["design"]
        if not isinstance(value, dict):
            raise ValueError("Invalid family design.")
        discussion = value.get("discussion", [])
        if not isinstance(discussion, list) or len(discussion)>80 or any(
                not isinstance(m,dict) or m.get("role") not in ("user","agent")
                or not isinstance(m.get("text"),str) for m in discussion):
            raise ValueError("Invalid design conversation.")
        data["design"] = {**validate_design({k:v for k,v in value.items() if k!="discussion"}),
                          "discussion": discussion}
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
        from .chat_titles import lookup
        session.conversation_title = lookup(workspace,key,data["title"])
    session.design = data.get("design", {})
    session.workspace = workspace
    session.workspace_states.clear()
    session.plan_mode = data.get("plan_mode", False)
    session.last_reply = data.get("last_reply", "")
    session.draft_requests = data.get("draft_requests", [])[-4:]
    session.steps = data.get("steps", [])
    session.history = data.get("history", [])
    refs = data.get("input_references", {}) if key != "saved" else {}
    session.input_references = {}
    if isinstance(refs, dict):
        for index, item in refs.items():
            if isinstance(item, dict) and all(isinstance(item.get(k), list) and all(
                    isinstance(x, str) and Path(x).is_absolute() for x in item[k]) for k in ("images", "references")):
                folders = item.get("folders", [])
                session.input_references[index] = {**item, "folders":folders if isinstance(folders,list) else []}
    session.review_id = None
    saved_review = data.get("review_id")
    if saved_review and session.steps and session.plan_mode:
        from ..analysis_dag.readiness import inspect_plan
        if not inspect_plan(session.steps, session.workspace)["issues"]:
            session.review_id = saved_review
            num = data.get("review_number")
            if type(num) is int and num >= 0:
                session.review_number = num
    session.model_context.restore_compaction(session.history, data.get("compaction"))
    session.restore_trajectory(data.get("trajectory"), data.get("trajectory_usage"))
    session.result = data.get("result")
    session.run_steps = []
    session.run_state = ("", "")
    if session.result and session.result.get("manifest"):
        session.run_state = (Path(session.result["manifest"]).parent.name, session.result.get("status", ""))
    session.emit("transcript_reset", {"conversation": True, "new_chat": key == "new"})
    # Activity is display-only. Older checkpoints contain just the dialogue.
    by_position = {}
    ledger = session.trace if session.desktop_activity and key != "saved" else ()
    thoughts = {r["id"]: r for r in ledger if r["kind"] == "thinking"}
    user_positions = [i for i, msg in enumerate(session.history, 1) if msg["role"] == "user"]
    records = data.get("display_activity")
    if isinstance(records, list):
        for row in records[-250:]:
            if (isinstance(row, dict) and type(row.get("after")) is int
                    and 0 < row["after"] <= len(session.history)
                    and isinstance(row.get("text"), str) and len(row["text"]) <= 131072
                    and isinstance(row.get("id"), str) and re.fullmatch("thought-[0-9a-f]{32}",row["id"])
                    and isinstance(row.get("model"),str) and type(row.get("elapsed_ms")) is int
                    and ((row["text"] and row.get("status") in ("completed","failed","cancelled"))
                         or (not row["text"] and row.get("status")=="unavailable" and row.get("summary") is True))):
                trace = thoughts.get(row["id"])
                if trace:
                    # Older clients anchored all reasoning to the first prompt,
                    # even when a correction had already opened another turn.
                    if "after" not in trace and 0 < trace["turn"] <= len(user_positions):
                        row["after"] = max(row["after"], user_positions[trace["turn"] - 1])
                    row.setdefault("started_at", trace["at"] - row["elapsed_ms"])
                session.thinking_records.append(row)
                by_position.setdefault(row["after"], []).append(("thinking_end", row))
    # Reuse the bounded, sanitized tool ledger. Only replay entries with a known
    # dialogue position. A portable manual checkpoint has no private chat UI.
    for r in ledger:
        pos = r.get("after")
        if (r["kind"] != "tool" or type(pos) is not int or not 0 < pos <= len(session.history)
                or not all(isinstance(r.get(k), str) for k in ("title", "status", "output", "error"))
                or type(r.get("elapsed_ms")) is not int):
            continue
        tool = {k: r[k] for k in ("id", "title", "status", "output", "error", "elapsed_ms")}
        if tool["status"] == "running":
            tool["status"] = "cancelled"
        tool.update(after=pos, started_at=r["at"])
        by_position.setdefault(pos, []).append(("execution_detail", tool))
    # Use ledger order for ties (fast local calls can finish in the same millisecond).
    order = {r["id"]: i for i, r in enumerate(ledger)}
    for rows in by_position.values():
        rows.sort(key=lambda event: order.get(event[1]["id"], -1))
    checks={}
    local=data.get("local_checks")
    if isinstance(local,list) and key!="saved":
        for item in local[-100:]:
            if (isinstance(item,dict) and type(item.get("after")) is int and 0<=item["after"]<=len(session.history)
                    and all(isinstance(item.get(k),str) and len(item[k])<=256
                            for k in ("name","label","action","status","time"))):
                session.local_checks.append(item)
                checks.setdefault(item["after"],[]).append(item)
    def restore_checks(index):
        for item in checks.get(index,[]):
            session.notice(f"{item['time']} · {item['label']} · {item['action']} · {item['status']}")
    restore_checks(0)
    from ..llm.deltas import split_suggestions
    for index,msg in enumerate(session.history,1):
        text=msg["content"]
        if msg["role"]=="assistant":
            text,_=split_suggestions(text)
        session.emit("transcript_delta", {"restored": True, "history_index":index-1,
            "attachments":session.input_references.get(str(index-1), {}),
            "image_count": len(session.input_references.get(str(index-1), {}).get("images", [])), "item": {
            "role": "user" if msg["role"] == "user" else "agent", "text": text,
            "item_type": "message" if msg["role"] == "user" else "markdown"}})
        restore_checks(index)
        if session.desktop_activity:
            for event, record in by_position.get(index,[]):
                session.emit(event, {**record, "restored":True})
    session.snapshot()
    session.emit("desktop_design", session.design)
    session.notice("New conversation" if key == "new" else "Resumed · " + title(session.history))

"""Save the visible session context and draft in the current workspace."""
import json
import os
from tempfile import NamedTemporaryFile
from pathlib import Path
from ..analysis_dag.plan import validate


def location(session):
    return session.workspace / ".oggi" / "session.json"


def save(session):
    path = location(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    record = {"version": 1, "workspace": str(session.workspace.resolve()), "history": session.history,
              "steps": session.steps, "result": session.result, "draft_requests": session.draft_requests}
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        try:
            json.dump(record, tmp, ensure_ascii=False, indent=2)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            Path(tmp.name).unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return path


def resume(session):
    path = location(session)
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version") != 1 or Path(data["workspace"]) != session.workspace.resolve():
        raise ValueError("This checkpoint belongs to another workspace or version.")
    steps = validate(data["steps"]) if data["steps"] else []
    history = data["history"]
    if not isinstance(history, list) or any(not isinstance(m, dict) or m.get("role") not in ("user", "assistant")
            or not isinstance(m.get("content"), str) for m in history):
        raise ValueError("Invalid checkpoint history.")
    requests = data.get("draft_requests", [])
    if not isinstance(requests, list) or not all(isinstance(x, str) for x in requests):
        raise ValueError("Invalid checkpoint research request.")
    session.reset_context()
    session.draft_requests = requests[-4:]
    session.steps = steps
    session.history = history
    session.result = data.get("result")
    session.run_steps = []
    session.run_state = ("", "")
    session.emit("transcript_reset", {})
    for msg in session.history:
        session.emit("transcript_delta", {"restored": True, "item": {
            "role": "user" if msg["role"] == "user" else "agent", "text": msg["content"],
            "item_type": "message" if msg["role"] == "user" else "markdown"}})
    session.snapshot()
    return path

"""Move per-workspace snapshots without ever removing analysis data."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re

from . import checkpoint, chat_titles

_AREAS = ("active", "archive", "trash")


def _location(root, key, area):
    if area not in _AREAS or not re.fullmatch(r"saved|[0-9a-f]{32}", key):
        raise ValueError("Invalid conversation or folder.")
    original = checkpoint._path(root, key)
    dest = original if area == "active" else original.parent / area / original.name
    if original.parent.is_symlink() or dest.parent.is_symlink() or dest.is_symlink():
        raise ValueError("Cannot move a linked conversation.")
    return dest


def _rows(root, area):
    entries = []
    keys = [f.stem for f in (checkpoint.folder(root) / area).glob("*.json") if f.stem != "saved"]
    for key in [*keys, "saved"]:
        try:
            file = _location(root, key, area)
            if not file.is_file():
                continue
            meta = checkpoint._summary(file)
            if meta["workspace"] != str(root):
                continue
            stamp = file.stat().st_mtime
            date = datetime.fromtimestamp(stamp, timezone(timedelta(hours=8)))
            entries.append({"id": key, "title": chat_titles.lookup(root,key," ".join(meta["title"].split())[:100]),
                            "time": date.strftime("%Y-%m-%d %H:%M"), "mtime": stamp})
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return sorted(entries, key=lambda item: item["mtime"], reverse=True)


def handle(session, data):
    root = Path(data["path"]).resolve(strict=True)
    if root != session.workspace.resolve() and not checkpoint.folder(root).is_dir() and not (root / ".oggi").is_dir():
        raise ValueError("Workspace changed. Refresh the conversation list.")
    action = data["action"]
    if action=="rename":
        key=data["id"]
        path=_location(root,key,"active")
        if checkpoint._summary(path)["workspace"] != str(root):
            raise ValueError("Conversation not found in this workspace.")
        chat_titles.rename(root,key,data["title"])
        if root == session.workspace.resolve() and key == session.session_id:
            session.conversation_title=data["title"].strip()
    elif action in ("complete","reopen"):
        key = data["id"]
        path = _location(root,key,"active")
        if not path.is_file() or checkpoint._summary(path)["workspace"] != str(root):
            raise ValueError("Conversation not found in this workspace.")
        marker = path.parent / ("." + path.name + ".completed")
        if action == "complete":
            if not marker.exists():
                marker.open("x").close()
        else:
            marker.unlink(missing_ok=True)
    elif action != "list":
        src, key = data["source"], data["id"]
        dst = {("active", "archive"): "archive", ("active", "trash"): "trash",
               ("archive", "trash"): "trash", ("archive", "restore"): "active",
               ("trash", "restore"): "active"}.get((src, action))
        if dst is None or session.run_state[1] == "running":
            raise ValueError("Cannot move this conversation now.")
        old, new = _location(root, key, src), _location(root, key, dst)
        if not old.is_file() or checkpoint._summary(old)["workspace"] != str(root):
            raise ValueError("Conversation not found in this workspace.")
        new.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Exclusive destination creation protects concurrent saves and restores.
        try:
            os.link(old, new, follow_symlinks=False)
        except FileExistsError:
            raise ValueError("A conversation with that ID already exists. Nothing was overwritten.") from None
        try:
            if not old.samefile(new):
                raise ValueError("Conversation changed during the move.")
            old.unlink()
        except Exception:
            new.unlink(missing_ok=True)
            raise
        if root == session.workspace.resolve() and src == "active" and key == session.session_id:
            checkpoint.switch(session, root, "new")
    return {"path":str(root), "archive":_rows(root, "archive"), "trash":_rows(root, "trash"),
            "action":action, "id":data.get("id","")}


def catalog(paths):
    result = []
    for name in dict.fromkeys(paths[:20]):
        try:
            root = Path(name).resolve(strict=True)
            if not root.is_dir():
                continue
            for area in _AREAS:
                rows = checkpoint.choices(root)["chats"] if area == "active" else _rows(root,area)
                for item in rows:
                    file = _location(root,item["id"],"active")
                    result.append({**item, "path":str(root),"area":area,
                                   "completed":(file.parent/("."+file.name+".completed")).is_file()})
        except (ValueError, OSError):
            continue
    return sorted(result,key=lambda item:item["mtime"],reverse=True)

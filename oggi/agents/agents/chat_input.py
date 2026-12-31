"""Desktop-only queue controls and conversation branching."""
from typing import NamedTuple
import json
from uuid import uuid4

from . import checkpoint, trajectory


def identity(message, references=(), images=()):
    return message.strip(), tuple(references or ()), tuple(images or ())


class Input(NamedTuple):
    message: str
    review: object
    id: int
    priority: bool
    references: list
    images: list
    steer: bool = False
    editing: str | None = None

    @property
    def key(self):
        return identity(self.message, self.references, self.images)

    def public(self):
        text = self.message
        if text.split(maxsplit=1)[:1] == ["/api"]:
            text = "/api"
        return dict(id=self.id, priority=self.priority, message=text, references=self.references,
                    images=self.images, steer=self.steer, editing=self.editing)


def edit_queue(pending, data, active):
    index = next((i for i, item in enumerate(pending) if item.id == data.get("id")), None)
    if index is None:
        raise ValueError("这条消息已离开队列。")
    item, action = pending[index], data.get("action")
    if action == "remove":
        del pending[index]
    elif action == "hold":
        if item.editing is None:
            pending[index] = item._replace(editing=item.message)
    elif action in ("preview", "cancel"):
        if item.editing is None:
            return
        text = data.get("message") if action == "preview" else None
        if text is not None and (not isinstance(text, str) or text.split(maxsplit=1)[:1] == ["/api"]):
            raise ValueError("请在设置中配置连接。")
        pending[index] = item._replace(editing=text)
    elif action == "edit":
        message = data.get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("请输入消息。")
        if message.split(maxsplit=1)[0] in ("/cd", "/workspace", "/resume", "/new", "/api"):
            raise ValueError("此命令需单独发送。")
        if item.steer and message.lstrip().startswith(("/", "@", "$")):
            raise ValueError("纠偏消息仅支持纯文字。")
        # Deleting a rendered path from a pending message also withdraws its read grant.
        lines = set(message.splitlines())
        refs = [x for x in item.references if json.dumps(x, ensure_ascii=False) in lines]
        updated = item._replace(message=message, references=refs, review=None, editing=None)
        if updated.key == active or any(x.id != item.id and x.key == updated.key for x in pending):
            raise ValueError("消息重复。")
        pending[index] = updated
    elif action in ("up", "down"):
        target = index + (1 if action == "down" else -1)
        if 0 <= target < len(pending):
            other = pending[target]
            if other.steer != item.steer:
                raise ValueError("纠偏消息将优先处理。")
            pending[index] = other._replace(priority=item.priority)
            pending[target] = item._replace(priority=other.priority)
    elif action == "steer":
        if item.editing is not None or item.images or item.references or item.message.lstrip().startswith(("/", "@", "$")):
            raise ValueError("请使用纯文字纠偏。")
        del pending[index]
        enqueue(pending, item._replace(priority=True, steer=True, review=None))
    else:
        raise ValueError("未知队列操作。")


def enqueue(pending, item):
    def rank(entry):
        return 0 if entry.steer else 1 if entry.priority else 2
    index = next((i for i, current in enumerate(pending) if rank(current) > rank(item)), len(pending))
    pending.insert(index, item)


def fork(session, data):
    """Copy the selected dialogue prefix without inheriting later state or authorizations."""
    index = data.get("index")
    history = session.history[:]
    if type(index) is not int or not 0 <= index < len(history):
        raise ValueError("找不到原消息，请重新打开会话。")
    edit = data.get("edit") is True
    if edit and history[index]["role"] != "user":
        raise ValueError("请选择自己的消息。")
    end = index if edit else index + 1
    key = uuid4().hex
    root = session.workspace
    prefix = history[:end]
    title = "分支 · " + checkpoint.title(prefix)[:90]
    record = dict(version=1, workspace=str(root), history=prefix, steps=[], draft=0, messages=end,
                  title=title, session_id=key, plan_mode=session.plan_mode,
                  last_reply=next((m["content"] for m in reversed(prefix) if m["role"] == "assistant"), ""))
    # Activity anchored to the last user prompt may describe later work.
    with session.activity_lock:
        thoughts = [r for r in session.thinking_records if 0 < r["after"] < end]
    record["display_activity"] = thoughts
    record["trajectory"] = trajectory.from_history(
        prefix, ledger=session.trajectory_records(activity=None), thoughts=thoughts)
    refs = dict(getattr(session, "input_references", {}))
    record["input_references"] = {str(i):refs[str(i)] for i in range(end) if str(i) in refs}
    checkpoint._write(checkpoint._path(root, key), record)
    return dict(path=str(root), id=key, source=session.session_id,
                draft=history[index]["content"] if edit else "",
                attachments=refs.get(str(index), {}) if edit else {})

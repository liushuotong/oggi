"""Bounded, display-only activity ledger for the desktop trajectory view.

Records never enter model prompts. They summarise the visible dialogue,
reasoning display, tool runs, compaction and measured request usage. Only short
text is kept here; provider replays and credentials stay out.
"""
import time
from uuid import uuid4

MAX_RECORDS = 400
MAX_TEXT = 8000
TEXT_BUDGET = 240000
KINDS = {"user", "assistant", "thinking", "tool", "compaction", "request"}


def new_id():
    return "tr-" + uuid4().hex[:16]


def now():
    return int(time.time() * 1000)


def clip(value, limit=MAX_TEXT):
    if not isinstance(value, str):
        return ""
    return value if len(value) <= limit else value[: limit - 1] + "\u2026"


def text_size(records):
    total = 0
    for row in records:
        for key in ("text", "output", "error", "title"):
            value = row.get(key)
            if isinstance(value, str):
                total += len(value)
    return total


def _trim(records, limit):
    if len(records) > limit:
        del records[: len(records) - limit]
    while len(records) > 1 and text_size(records) > TEXT_BUDGET:
        records.pop(0)


def bounded(records):
    _trim(records, MAX_RECORDS)
    return records


def add_usage(totals, row):
    totals["requests"] += 1
    hit, miss = row.get("hit"), row.get("miss")
    if type(hit) is int and type(miss) is int and min(hit, miss) >= 0:
        totals["hit"] += hit
        totals["miss"] += miss
        totals["measured"] += 1


def usage(records, saved=None):
    totals = {"hit": 0, "miss": 0, "requests": 0, "measured": 0}
    if isinstance(saved, dict) and all(type(saved.get(k)) is int and saved[k] >= 0 for k in totals):
        return {k: saved[k] for k in totals}
    for row in records:
        if row["kind"] == "request":
            add_usage(totals, row)
    return totals


def append(records, row, limit=MAX_RECORDS):
    """Append a row, or update the existing tool row with the same id."""
    same = None
    if row.get("kind") == "tool":
        for item in reversed(records):
            if (item.get("kind") == "tool" and item.get("id") == row.get("id")
                    and item.get("turn") == row.get("turn")):
                same = item
                break
    if same is not None:
        row["at"] = same["at"]
        if "after" in same:
            # Replay at the original position, but don't expose later output
            # when a branch ends between start and completion.
            if row.get("after") != same["after"]:
                row["updated_after"] = row.get("after")
            row["after"] = same["after"]
        same.update(row)
        _trim(records, limit)
        return same
    records.append(row)
    _trim(records, limit)
    return row


def load(rows):
    """Accept only complete records previously written by this module."""
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows[-MAX_RECORDS:]:
        if not isinstance(row, dict) or row.get("kind") not in KINDS:
            continue
        if not isinstance(row.get("id"), str) or not 0 < len(row["id"]) <= 120:
            continue
        if type(row.get("turn")) is not int or type(row.get("at")) is not int:
            continue
        result.append(row)
    return bounded(result)


def from_history(history, *, ledger=(), thoughts=()):
    """Reconstruct dialogue, optionally carrying display events into a branch.

    Only activity between retained messages belongs to the prefix. Request
    accounting and compaction belong to the original session.
    """
    anchors = {r["id"]: r["after"] for r in thoughts}
    dialogue = {}
    activity = {}
    for row in ledger:
        kind = row["kind"]
        if kind in ("user", "assistant") and type(row.get("history_index")) is int:
            dialogue[row["history_index"]] = row
        elif kind in ("tool", "thinking"):
            pos = anchors.get(row["id"]) if kind == "thinking" else row.get("after")
            last = row.get("updated_after", pos)
            if type(pos) is int and type(last) is int and 0 < pos <= last < len(history):
                activity.setdefault(pos, []).append(row)
    records = []
    turn = 0
    for i, message in enumerate(history or []):
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            continue
        role = message.get("role")
        if role == "user":
            turn += 1
        elif role != "assistant":
            continue
        original = dialogue.get(i)
        records.append({"id": original["id"] if original else new_id(), "kind": role,
                        "turn": turn, "at": original["at"] if original else 0,
                        "history_index": i, "text": clip(message["content"])})
        for row in activity.get(i + 1, ()):
            copied = dict(row, after=i + 1, turn=turn)
            if copied.get("status") == "running":
                copied["status"] = "cancelled"
            records.append(copied)
    return bounded(records)

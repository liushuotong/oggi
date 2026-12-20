"""Attempt-level usage ledger. Prices in USD per million tokens."""

from __future__ import annotations

import json
import math
import time
from collections import defaultdict
from decimal import Decimal


def check(ok, message):
    if not ok:
        raise ValueError(message)


def number(x):
    return type(x) in (int, float) and x >= 0 and math.isfinite(x)


def rates(prices):
    if prices is None:
        return {}
    check(isinstance(prices, dict) and len(prices) <= 100, "Expected a model price table")
    for name, row in prices.items():
        check(
            isinstance(name, str)
            and name
            and isinstance(row, dict)
            and {"input", "output"} <= row.keys() <= {"input", "output", "cached", "cache_write"}
            and all(number(v) for v in row.values()),
            "Specify nonnegative input and output prices per million tokens",
        )
    return prices


def charge(raw, prices):
    """input_tokens includes cached reads and writes; never add them twice."""
    check(isinstance(raw, dict), "Usage must be an object")
    if "calls" in raw:
        return combined(raw, prices)
    usage = dict(raw)
    for k, v in usage.items():
        if k in ("model", "session_id", "provider", "request_id", "finish_reason"):
            check(isinstance(v, str) and v.strip() and len(v) <= 256, "Invalid usage identifier")
        elif k in ("input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens"):
            check(type(v) is int and 0 <= v < 10**15, "Invalid token count")
        else:
            check(k == "cost_usd" and number(v), "Unsupported usage or invalid cost")
    cached = usage.get("cached_tokens", 0)
    writes = usage.get("cache_write_tokens", 0)
    check(cached + writes <= usage.get("input_tokens", 0), "Cache exceeds input")
    if "cost_usd" in usage:
        usage["cost_source"] = "reported"
    elif (rate := prices.get(usage.get("model"))) and {
        "input_tokens",
        "output_tokens",
    } <= usage.keys():
        counts = {
            "input": usage["input_tokens"] - cached - writes,
            "cached": cached,
            "cache_write": writes,
            "output": usage["output_tokens"],
        }
        if all(k in rate for k, v in counts.items() if v):
            usage["cost_usd"] = float(
                sum(Decimal(str(rate[k])) * v for k, v in counts.items() if v) / 1000000
            )
            usage["cost_source"] = "estimated"
    return usage


def lane_id(index):
    return chr(65 + index) if index < 26 else f"P{index + 1}"


def combined(raw, prices):
    calls = raw["calls"]
    check(
        set(raw) == {"calls"} and isinstance(calls, list) and len(calls) >= 2,
        "Invalid parallel usage",
    )
    normalized = []
    chair = isinstance(calls[-1], dict) and calls[-1].get("lane") == "chair"
    count = len(calls) - int(chair)
    check(count >= 2, "Missing proposal lanes")
    for i, call in enumerate(calls):
        lane = lane_id(i) if i < count else "chair"
        check(
            isinstance(call, dict)
            and call.get("lane") == lane
            and isinstance(call.get("usage"), dict)
            and "calls" not in call["usage"],
            "Invalid lane receipt",
        )
        check(
            number(call.get("start"))
            and number(call.get("finish"))
            and call["start"] <= call["finish"],
            "Invalid invocation time",
        )
        first = call.get("first_try")
        if first is not None:
            check(isinstance(first, dict) and first.get("error") and
                  number(first.get("start")) and number(first.get("finish")) and
                  first["start"] <= first["finish"] <= call["start"] and
                  isinstance(first.get("usage"), dict) and "calls" not in first["usage"],
                  "Invalid retry receipt")
            normalized.append(dict(lane=lane, route=call.get("route"), usage=charge(first["usage"], prices),
                                   start=first["start"], finish=first["finish"], error=first["error"]))
        u = charge(call["usage"], prices)
        normalized.append(
            {
                "lane": lane,
                "route": call.get("route"),
                "usage": u,
                "start": call["start"],
                "finish": call["finish"],
                "error": call.get("error"),
            }
        )
    result = {"calls": normalized, "model": "fusion"}
    for field in ("input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens"):
        if all(field in c["usage"] for c in normalized):
            result[field] = sum(c["usage"][field] for c in normalized)
    if all("cost_usd" in c["usage"] for c in normalized):
        result["cost_usd"] = float(sum(Decimal(str(c["usage"]["cost_usd"])) for c in normalized))
        result["cost_source"] = (
            "estimated"
            if any(c["usage"]["cost_source"] == "estimated" for c in normalized)
            else "reported"
        )
    return result


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS attempts(
        run TEXT, attempt INTEGER, stage TEXT, agent TEXT, started REAL, finished REAL,
        status TEXT, reserved REAL, usage TEXT, detail TEXT, PRIMARY KEY(run,attempt))""")


def entries(db, r):
    rows = db.execute(
        "SELECT attempt,stage,agent,started,finished,status,reserved,usage,detail FROM attempts WHERE run=? ORDER BY attempt",
        (r["run_id"],),
    )
    return [
        {
            "attempt": i,
            "stage": stage,
            "agent": agent,
            "started": start,
            "finished": finish,
            "status": status,
            "reserved_usd": reserve,
            "usage": json.loads(usage),
            "detail": detail,
        }
        for i, stage, agent, start, finish, status, reserve, usage, detail in rows
    ]


def spend(rows):
    total = 0
    for x in rows:
        usage = x["usage"]
        if "cost_usd" in usage:
            total += Decimal(str(usage["cost_usd"]))
        else:
            partial = sum(
                Decimal(str(c["usage"].get("cost_usd", 0))) for c in usage.get("calls", [])
            )
            total += max(Decimal(str(x["reserved_usd"] or 0)), partial)
    return total


def reserve(db, r, p, stage, now):
    ceiling = p.get("reserve_usd")
    check(ceiling is None or number(ceiling), "Invalid reservation")
    budget = r.get("budget_usd")
    if budget is not None:
        check(ceiling is not None, "Set a per-attempt USD reservation for budgeted work")
        check(
            spend(entries(db, r)) + Decimal(str(ceiling)) <= Decimal(str(budget)),
            "Insufficient remaining budget",
        )
    db.execute(
        "INSERT INTO attempts VALUES(?,?,?,?,?,NULL,'running',?,'{}',NULL)",
        (r["run_id"], r["attempts"], stage, p["agent"], now, ceiling),
    )


def finish(db, r, status, usage=None, detail=None):
    db.execute(
        """UPDATE attempts SET finished=?,status=?,usage=?,detail=?
    WHERE run=? AND attempt=? AND status='running'""",
        (time.time(), status, json.dumps(usage or {}), detail, r["run_id"], r["attempts"]),
    )


def summarize(rows, r):
    groups = defaultdict(lambda: dict(submissions=0, attempts=0, reported={}, missing={}))
    known = defaultdict(Decimal)
    invocations = []
    for item in rows:
        u = item["usage"]
        for c in u.get("calls", []):
            invocations.append(dict(c, attempt=item.get("attempt"), stage=item["stage"]))
        group = groups[item["agent"], u.get("model")]
        group["attempts"] += 1
        group["submissions"] += item["status"] == "submitted"
        for k in (
            "input_tokens",
            "output_tokens",
            "cost_usd",
            "cached_tokens",
            "cache_write_tokens",
        ):
            if k in u:
                target = (
                    "estimated"
                    if k == "cost_usd" and u.get("cost_source") == "estimated"
                    else "reported"
                )
                group.setdefault(target, {})[k] = group.get(target, {}).get(k, 0) + u[k]
            elif k in ("input_tokens", "output_tokens", "cost_usd"):
                group["missing"][k] = group["missing"].get(k, 0) + 1
        if u.get("calls") and u.get("cost_source") != "reported":
            for c in u["calls"]:
                if "cost_usd" in c["usage"]:
                    known[c["usage"]["cost_source"]] += Decimal(str(c["usage"]["cost_usd"]))
        elif "cost_usd" in u:
            known[u.get("cost_source", "reported")] += Decimal(str(u["cost_usd"]))
    budget = r.get("budget_usd")
    used = spend(rows)
    return {
        "attempts": r["attempts"],
        "attempts_without_result": r["attempts"] - len(r["history"]),
        "fusion_calls": invocations,
        "agents": [dict(agent=a, model=m, **g) for (a, m), g in groups.items()],
        "reported_usd": float(known["reported"]),
        "estimated_usd": float(known["estimated"]),
        "unsettled_usd": float(used - sum(known.values())),
        "unknown_cost_attempts": sum("cost_usd" not in x["usage"] for x in rows),
        "remaining_usd": None if budget is None else float(Decimal(str(budget)) - used),
        "records": rows,
    }

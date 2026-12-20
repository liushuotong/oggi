"""Transactional, single-user research journal and task dispatcher."""

import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import asdict
from functools import wraps
from inspect import signature
from pathlib import Path
from typing import Literal
from uuid import uuid4

from . import discovery, integrity, ledger
from .workflow import Action, Workflow, standard_workflow


def encode(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )


def require(cond, message):
    if not cond:
        raise ValueError(message)


def check_text(value, limit=256):
    require(
        isinstance(value, str) and value.strip() and len(value) <= limit, "Invalid text or length"
    )


def mutation(fn):
    """Deduplicate before version checks, and commit receipt and effects together."""
    sig = signature(fn)

    @wraps(fn)
    def call(self, *args, **kwargs):
        bound = sig.bind(self, *args, **kwargs)
        bound.apply_defaults()
        fields = dict(bound.arguments)
        del fields["self"]
        key = fields["request_id"]
        check_text(key)
        payload = encode([fn.__name__, fields])
        require(len(payload.encode()) <= 262144, "Input exceeds 256 KiB. Pass references instead.")
        with self._db(write=True) as db:
            row = db.execute("SELECT input,output FROM receipts WHERE id=?", (key,)).fetchone()
            if row:
                require(row[0] == payload, "request_id already used for different input")
                return json.loads(row[1])
            result = self._dispatch(db, fn.__name__, fields)
            db.execute("INSERT INTO receipts VALUES(?,?,?)", (key, payload, encode(result)))
            return result

    return call


class Engine:
    """A single trusted workspace. Supply a dedicated directory per trust boundary."""

    def __init__(self, home: str | Path, workflow: Workflow = standard_workflow):
        root = Path(home).expanduser().resolve()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = root / "journal.sqlite3"
        self.path.touch(mode=0o600, exist_ok=True)
        self.workflow = workflow
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            ledger.init(db)
            db.executescript("""
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY, input TEXT, output TEXT);
            CREATE TABLE IF NOT EXISTS events(run TEXT, version INTEGER, body TEXT, PRIMARY KEY(run,version));
            CREATE TABLE IF NOT EXISTS artifacts(run TEXT, id TEXT, version INTEGER, body TEXT, PRIMARY KEY(run,id));
            CREATE INDEX IF NOT EXISTS history ON artifacts(run,version);
            """)

    @contextmanager
    def _db(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                if write:
                    db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _load(self, db, run_id):
        row = db.execute("SELECT state FROM runs WHERE id=?", (run_id,)).fetchone()
        require(row is not None, "Unknown run_id")
        return json.loads(row[0])

    @staticmethod
    def _view(r):
        out = {
            k: v
            for k, v in r.items()
            if k not in ("token", "stages", "inputs", "cursor", "previous")
        }
        out["stage"] = r["stages"][r["cursor"]]["name"]
        out["lease_expired"] = bool(r.get("expires_at") and r["expires_at"] <= time.time())
        return out

    def research_status(self, run_id: str) -> dict[str, object]:
        """Inspect progress, owner, budget and lease without revealing the lease token."""
        with self._db() as db:
            return self._view(self._load(db, run_id))

    def research_list(self, limit: int = 20, offset: int = 0) -> dict[str, object]:
        """List recent research runs in this workspace."""
        require(1 <= limit <= 100 and offset >= 0, "Invalid page")
        with self._db() as db:
            rows = db.execute(
                "SELECT state FROM runs ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset)
            )
            return {"runs": [self._view(json.loads(row[0])) for row in rows]}

    def research_events(self, run_id: str, after: int = 0, limit: int = 50) -> dict[str, object]:
        """Read an ordered audit timeline after a version, including recorded model usage."""
        require(1 <= limit <= 100 and after >= 0, "Invalid page")
        with self._db() as db:
            self._load(db, run_id)
            rows = db.execute(
                "SELECT body FROM events WHERE run=? AND version>? ORDER BY version LIMIT ?",
                (run_id, after, limit),
            )
            return {"events": [json.loads(row[0]) for row in rows]}

    def research_wait(self, run_id: str, after: int, timeout: float = 10) -> dict[str, object]:
        """Wait up to 20 seconds for events after a version without holding a database lock."""
        require(0 <= timeout <= 20, "Invalid wait timeout")
        deadline = time.monotonic() + timeout
        while True:
            result = self.research_events(run_id, after)
            if result["events"] or time.monotonic() >= deadline:
                return result
            time.sleep(min(0.25, max(0, deadline - time.monotonic())))

    def research_usage(self, run_id: str) -> dict[str, object]:
        """Inspect per-attempt cost, model usage, failures, reservations and budget."""
        with self._db() as db:
            db.execute("BEGIN")
            r = self._load(db, run_id)
            return self._usage(db, r)

    def _usage(self, db, r):
        rows = ledger.entries(db, r)
        if len(rows) < r["attempts"]:  # existing v0.1 runs
            early = r["attempts"] - len(rows)
            rows = [
                dict(
                    stage=h["stage"],
                    agent=h["agent"],
                    status="submitted",
                    usage=h["usage"],
                    reserved_usd=None,
                )
                for h in r["history"][:early]
            ] + rows
        return ledger.summarize(rows, r)

    def research_artifacts(self, run_id: str) -> dict[str, object]:
        """List immutable results, including superseded attempts."""
        with self._db() as db:
            return {"artifacts": self._load(db, run_id)["history"]}

    def research_read_artifact(
        self, run_id: str, artifact_id: str, offset: int = 0, limit: int = 16000
    ) -> dict[str, object]:
        """Read a page of UTF-8 JSON by character offset. No filesystem paths accepted."""
        require(offset >= 0 and 1 <= limit <= 65536, "Invalid page")
        with self._db() as db:
            row = db.execute(
                "SELECT body FROM artifacts WHERE run=? AND id=?", (run_id, artifact_id)
            ).fetchone()
            require(row is not None, "Unknown artifact in this run")
            return {
                "text": row[0][offset : offset + limit],
                "next": offset + limit if offset + limit < len(row[0]) else None,
            }

    def research_export(self, run_id: str) -> dict[str, object]:
        """Return the research record as JSON. Check state before treating it as finished."""
        with self._db() as db:
            db.execute("BEGIN")
            r = self._load(db, run_id)
            return {
                "schema": "oggi.agents.research/3"
                if all("digest" in h for h in r["history"])
                else "oggi.agents.research/2",
                "usage": self._usage(db, r),
                "run": self._view(r),
                "inputs": r["inputs"],
                "stages": r["stages"],
                "artifacts": {
                    i: json.loads(s)
                    for i, s in db.execute(
                        "SELECT id,body FROM artifacts WHERE run=? ORDER BY version", (run_id,)
                    )
                },
                "events": [
                    json.loads(s)
                    for (s,) in db.execute(
                        "SELECT body FROM events WHERE run=? ORDER BY version", (run_id,)
                    )
                ],
            }

    def research_audit(self, run_id: str) -> dict[str, object]:
        """Independently check journal evidence, split membership and recorded statistics."""
        return integrity.verify(self.research_export(run_id))

    def research_report(self, run_id: str) -> dict[str, object]:
        """Return a Markdown report with paired results and full evidence index."""
        from .report import markdown

        snapshot = self.research_export(run_id)
        integrity.verify(snapshot)
        return {"markdown": markdown(snapshot)}

    @mutation
    def research_create(
        self,
        question: str,
        request_id: str,
        inputs: dict | None = None,
        checkpoints: bool = True,
        max_revisions: int = 2,
        max_attempts: int = 48,
        profile: Literal["default", "discovery"] = "default",
        budget_usd: float | None = None,
        prices: dict | None = None,
    ) -> dict[str, object]:
        """Start a run. Choose profile=discovery for controlled method comparisons. Provide small inputs, never secrets or held-out outcomes."""

    @mutation
    def task_claim(
        self,
        run_id: str,
        agent: str,
        request_id: str,
        lease_seconds: int = 900,
        expected_version: int | None = None,
        reserve_usd: float | None = None,
    ) -> dict[str, object]:
        """Lease the next stage. Use a distinct reviewer identity. Return token is private."""

    @mutation
    def task_heartbeat(
        self, run_id: str, token: str, request_id: str, lease_seconds: int = 900
    ) -> dict[str, object]:
        """Extend a live lease. Expired or revoked tokens cannot write."""

    @mutation
    def task_submit(
        self,
        run_id: str,
        token: str,
        request_id: str,
        result: dict,
        action: Action = "advance",
        usage: dict | None = None,
    ) -> dict[str, object]:
        """Submit required fields or stop with a reason. Usage may include model and token counts."""

    @mutation
    def _runner_submit(
        self,
        run_id: str,
        token: str,
        request_id: str,
        result: dict,
        action: Action = "advance",
        usage: dict | None = None,
    ) -> dict:
        """Private operator runner entry."""

    @mutation
    def task_fail(
        self, run_id: str, token: str, request_id: str, reason: str, usage: dict | None = None
    ) -> dict[str, object]:
        """Record a failed attempt with usage, revoke its lease and pause for reconciliation."""

    @mutation
    def research_control(
        self,
        run_id: str,
        expected_version: int,
        request_id: str,
        action: Literal["pause", "resume", "cancel"],
        reason: str,
    ) -> dict[str, object]:
        """Pause, resume or cancel a run. Pausing revokes any active lease."""

    @mutation
    def decide(
        self,
        run_id: str,
        expected_version: int,
        request_id: str,
        action: Literal["approve", "reject", "retry"],
        reason: str,
    ) -> dict[str, object]:
        """Operator only. Approve/reject checkpoints or authorize retry after reconciliation."""

    @mutation
    def account(
        self,
        run_id: str,
        expected_version: int,
        request_id: str,
        action: Literal["budget", "settle"],
        amount: float,
        reason: str,
        attempt: int | None = None,
    ) -> dict[str, object]:
        """Operator only. Change budget or record final charge for an ended attempt."""

    def _dispatch(self, db, op, p):
        now = time.time()
        event = {"event": op, "time": now}
        extra = {}
        if op == "research_create":
            check_text(p["question"], 4096)
            require(
                type(p["checkpoints"]) is bool
                and type(p["max_revisions"]) is int
                and type(p["max_attempts"]) is int,
                "Invalid run options",
            )
            require(
                p["inputs"] is None or isinstance(p["inputs"], dict), "Inputs must be a JSON object"
            )
            require(
                0 <= p["max_revisions"] <= 10 and 1 <= p["max_attempts"] <= 100, "Invalid budget"
            )
            require(p["profile"] in ("default", "discovery"), "Invalid profile")
            workflow = (
                discovery.discovery_workflow if p["profile"] == "discovery" else self.workflow
            )
            require(p["budget_usd"] is None or ledger.number(p["budget_usd"]), "Invalid budget")
            inputs = p["inputs"] or {}
            if inputs.get("execution") == "managed" and inputs.get("native"):
                # Concurrent approvals serialize under BEGIN IMMEDIATE.
                for (raw,) in db.execute("SELECT state FROM runs ORDER BY rowid DESC"):
                    existing = json.loads(raw)
                    previous = existing.get("inputs") or {}
                    if (existing["state"] not in ("completed", "cancelled", "stopped", "exhausted")
                            and existing["workflow"] == workflow.name
                            and existing["question"] == p["question"]
                            and previous.get("data") == inputs.get("data")
                            and previous.get("project") == inputs.get("project")):
                        raise ValueError("Existing study: " + existing["run_id"] + " (" +
                                         existing["state"] + "). Inspect or continue that run.")
            r = dict(
                prices=ledger.rates(p["prices"]),
                budget_usd=p["budget_usd"],
                run_id=uuid4().hex,
                workflow=workflow.name,
                stages=[asdict(s) for s in workflow.stages],
                state="ready",
                version=0,
                cursor=0,
                history=[],
                attempts=0,
                revisions=0,
                **{
                    k: p[k]
                    for k in ("question", "inputs", "checkpoints", "max_attempts", "max_revisions")
                },
            )
            if r["checkpoints"] and r["stages"][0]["checkpoint"]:
                r["state"] = "checkpoint"
        else:
            r = self._load(db, p["run_id"])
        stage = r["stages"][r["cursor"]]
        event["stage"] = stage["name"]
        if p.get("expected_version") is not None:
            require(r["version"] == p["expected_version"], "Version conflict")
        if "reason" in p and op != "task_fail":
            require(type(p["expected_version"]) is int, "Version required")
            check_text(p["reason"], 2000)
            event.update(action=p["action"], reason=p["reason"])
        if "token" in p:
            require(
                r["state"] == "running"
                and secrets.compare_digest(p["token"], r["token"])
                and r["expires_at"] > now,
                "Invalid or expired lease",
            )
        if "lease_seconds" in p:
            require(1 <= p["lease_seconds"] <= 86400, "Invalid lease duration")

        if op == "task_claim":
            check_text(p["agent"])
            require(
                r["state"] == "ready",
                "Run is not ready. Inspect status and reconcile expired work.",
            )
            require(r["attempts"] < r["max_attempts"], "Attempt budget exhausted")
            if stage["independent_from"]:
                last = next(
                    h for h in reversed(r["history"]) if h["stage"] == stage["independent_from"]
                )
                require(last["agent"] != p["agent"], "A different reviewer is required")
            r["attempts"] += 1
            ledger.reserve(db, r, p, stage["name"], now)
            r.update(
                state="running",
                owner=p["agent"],
                token=secrets.token_urlsafe(),
                expires_at=now + p["lease_seconds"],
            )
            event["agent"] = p["agent"]
            extra = dict(token=r["token"], contract=stage, inputs=r["inputs"])
        elif op == "task_heartbeat":
            r["expires_at"] = now + p["lease_seconds"]
            event["agent"] = r["owner"]
        elif op in ("task_submit", "_runner_submit"):
            if r["workflow"] in (discovery.discovery_workflow.name, "operator-project-v1"):
                protected = (
                    stage["name"] == "audit"
                    or (r.get("inputs") or {}).get("execution") == "managed"
                )
                require(
                    not protected or op == "_runner_submit", "Trusted runner submission required"
                )
            event.update(self._submit(db, r, stage, p))
        elif op == "task_fail":
            check_text(p["reason"], 2000)
            usage = ledger.charge(p["usage"] or {}, r.get("prices", {}))
            ledger.finish(db, r, "failed", usage, p["reason"])
            event.update(agent=r["owner"], usage=usage, reason=p["reason"])
            r.update(state="paused", previous="reconcile")
        elif op == "research_control":
            if r["state"] == "running":
                ledger.finish(db, r, "interrupted", detail=p["reason"])
            action = p["action"]
            require(
                r["state"] not in ("completed", "stopped", "cancelled", "exhausted"),
                "Run is closed",
            )
            if action == "pause" and r["state"] != "paused":
                r["previous"] = "reconcile" if r["state"] == "running" else r["state"]
                r["state"] = "paused"
            elif action == "resume" and r["state"] == "paused":
                r["state"] = r.pop("previous")
            elif action == "cancel":
                r["state"] = "cancelled"
            else:
                raise ValueError("Invalid control transition")
        elif op == "account":
            require(ledger.number(p["amount"]), "Invalid USD amount")
            event["amount"] = p["amount"]
            if p["action"] == "budget":
                event["previous_budget"] = r.get("budget_usd")
                r["budget_usd"] = p["amount"]
            elif p["action"] == "settle":
                row = db.execute(
                    "SELECT usage,status FROM attempts WHERE run=? AND attempt=?",
                    (r["run_id"], p["attempt"]),
                ).fetchone()
                require(row and row[1] != "running", "Expected a finished attempt")
                usage = json.loads(row[0])
                event.update(previous_usage=usage.copy(), attempt=p["attempt"])
                usage.update(cost_usd=p["amount"], cost_source="reported")
                db.execute(
                    "UPDATE attempts SET usage=? WHERE run=? AND attempt=?",
                    (encode(usage), r["run_id"], p["attempt"]),
                )
            else:
                raise ValueError("Unknown account action")
        elif op == "decide":
            if r["state"] == "checkpoint" and p["action"] in ("approve", "reject"):
                r["state"] = "ready" if p["action"] == "approve" else "stopped"
            elif p["action"] == "retry" and (
                r["state"] == "reconcile"
                or (r["state"] == "paused" and r.get("previous") == "reconcile")
                or (r["state"] == "running" and r["expires_at"] <= now)
            ):
                r.pop("previous", None)
                ledger.finish(db, r, "expired", detail=p["reason"])
                r["state"] = "ready" if r["attempts"] < r["max_attempts"] else "exhausted"
            else:
                raise ValueError("Invalid operator transition")
        elif op != "research_create":
            raise ValueError("Unknown mutation")
        if r["state"] != "running":
            for k in ("token", "owner", "expires_at"):
                r.pop(k, None)
        r["version"] += 1
        event.update(version=r["version"], state=r["state"])
        db.execute(
            "INSERT INTO runs VALUES(?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state",
            (r["run_id"], encode(r)),
        )
        db.execute("INSERT INTO events VALUES(?,?,?)", (r["run_id"], r["version"], encode(event)))
        return self._view(r) | extra

    def _submit(self, db, r, stage, p):
        action = p["action"]
        result = p["result"]
        require(isinstance(result, dict), "Result must be a JSON object")
        require(action in ("advance", "revise", "stop"), "Invalid action")
        if action == "revise":
            require(stage["revise_to"], "This stage cannot revise")
        if action == "stop":
            check_text(result.get("reason"), 4000)
        else:
            for field in stage["required"]:
                value = result.get(field)
                require(
                    value is not None
                    and (not isinstance(value, str) or value.strip())
                    and value != []
                    and value != {},
                    f"Missing required field: {field}",
                )
            if "evidence_ids" in stage["required"]:
                refs = result["evidence_ids"]
                require(
                    isinstance(refs, list) and all(isinstance(i, str) for i in refs),
                    "Expected artifact IDs",
                )
                latest = {h["stage"]: h["id"] for h in r["history"]}
                require(set(refs) <= set(latest.values()), "Unknown or superseded evidence")
                if r["workflow"] == standard_workflow.name and stage["name"] == "draft":
                    require(
                        {latest["experiment"], latest["validate"]} <= set(refs),
                        "Cite the latest experiment and validation",
                    )
        destination = None
        if action != "stop" and r["workflow"] == discovery.discovery_workflow.name:
            result = dict(result)
            destination = discovery.apply(db, r, stage["name"], result, action)
        usage = ledger.charge(p["usage"] or {}, r.get("prices", {}))
        ledger.finish(db, r, "submitted", usage)
        record = {
            "id": uuid4().hex,
            "digest": integrity.digest(result),
            "stage": stage["name"],
            "agent": r["owner"],
            "action": action,
            "usage": usage,
        }
        db.execute(
            "INSERT INTO artifacts VALUES(?,?,?,?)",
            (r["run_id"], record["id"], r["version"] + 1, encode(result)),
        )
        r["history"].append(record)
        if action == "stop":
            r["state"] = "stopped"
        elif destination:
            if destination.startswith("."):
                r["state"] = destination[1:]
            else:
                r["cursor"] = next(i for i, s in enumerate(r["stages"]) if s["name"] == destination)
        elif action == "revise":
            require(stage["revise_to"], "This stage cannot revise")
            if r["revisions"] >= r["max_revisions"]:
                r["state"] = "exhausted"
            else:
                r["revisions"] += 1
                r["cursor"] = next(
                    i for i, s in enumerate(r["stages"]) if s["name"] == stage["revise_to"]
                )
        elif r["cursor"] == len(r["stages"]) - 1:
            r["state"] = "completed"
        else:
            r["cursor"] += 1
        if r["state"] == "running":
            r["state"] = (
                "checkpoint"
                if r["checkpoints"] and r["stages"][r["cursor"]]["checkpoint"]
                else "ready"
            )
            if r["attempts"] >= r["max_attempts"]:
                r["state"] = "exhausted"
        return record

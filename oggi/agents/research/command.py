"""Research runs share the normal plan, approval and execution lifecycle."""
import json
from pathlib import Path
import signal
import sqlite3
import time
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import Engine, auto, projects, worker
from .engine import require
from ..llm.settings import config_path


def add_parser(sub):
    parser = sub.add_parser("research", help="Hypothesis tests and shared project research (research cycle)",
                            epilog="For desktop research cycles, discovery, manuscripts and approvals, use oggi research cycle --help.")
    parser.add_argument("operation", choices=("start", "project", "list", "status", "continue",
                        "approve", "reject", "retry", "pause", "cancel", "audit", "report", "usage"))
    parser.add_argument("--data", help="Workspace CSV/TSV with 40..4000 independent complete rows")
    parser.add_argument("--question")
    parser.add_argument("--query", help="Literature search terms")
    parser.add_argument("--project", help="Previously registered repository, suite or paper")
    parser.add_argument("--run", help="Run ID for an existing study")
    parser.add_argument("--reason", help="Reason for an operator decision")
    parser.set_defaults(func=main)
    return parser


def validate(args):
    op = args.operation
    if op == "start":
        require(args.data and args.question, "Supply --data and --question")
        path = Path(args.data)
        require(not path.is_absolute() and ".." not in path.parts, "Use a workspace-relative table")
    elif op == "project":
        require(args.project, "Supply --project")
    elif op != "list":
        require(args.run, "Supply --run from the recorded study list")
    if op in ("approve", "reject", "retry", "pause", "cancel"):
        require(args.reason, "Supply --reason for this decision")


def configuration():
    path = config_path().with_name("research.json")
    require(path.is_file(), "Configure the two model routes in " + str(path))
    cfg = json.loads(path.read_text())
    require("roles" not in cfg, "Expected model settings, not executable adapters")
    return dict(cfg, root=str(Path.cwd()))


def summary(state):
    return {k: state[k] for k in ("run_id", "question", "workflow", "stage", "state",
            "version", "attempts", "finding", "lease_expired") if k in state}


def recent(workspace, limit=5):
    home = workspace / ".oggi" / "research"
    if not (home / "journal.sqlite3").is_file():
        return []
    try:
        db = sqlite3.connect((home / "journal.sqlite3").as_uri() + "?mode=ro", uri=True, timeout=.2)
        try:
            return [summary(json.loads(row[0])) for row in
                    db.execute("SELECT state FROM runs ORDER BY rowid DESC LIMIT ?", (limit,))]
        finally:
            db.close()
    except (sqlite3.Error, ValueError):
        # A damaged or locked research journal must not disable unrelated chat.
        return []


def advance(engine, rid, config):
    """Retry one failed reasoning call per stage, never repeat measurements."""
    retried = set()
    state = engine.research_status(rid)
    while state["state"] == "ready":
        stage = state["stage"]
        print(json.dumps({"stage": stage, "attempt": state["attempts"] + 1}), flush=True)
        try:
            state = worker.work(engine, rid, config)
        except worker.InferenceFailure as exc:
            failed = engine.research_status(rid)
            if (stage in retried or failed["version"] != exc.version
                    or failed["attempts"] >= failed["max_attempts"]):
                raise
            retried.add(stage)
            time.sleep(1)
            state = engine.decide(rid, exc.version, uuid4().hex, "retry", "Retry inference once")
        if state.get("waiting_for"):
            raise RuntimeError("Missing adapter for " + stage)
    return state


def run(args, folder):
    validate(args)
    home = Path.cwd() / ".oggi" / "research"
    engine = Engine(home)
    registry = config_path().with_name("research-projects.json")
    op = args.operation
    if op == "list":
        return {"runs": [summary(s) for s in engine.research_list(100)["runs"]],
                "projects": list(projects.definitions(registry)) if registry.exists() else []}
    config = folder / "models.json"
    if op == "start":
        config.write_text(json.dumps(configuration()))
        state = auto.launch(engine, config, args.question, args.data, uuid4().hex, args.query)
    elif op == "project":
        state = projects.begin(engine, registry, args.project, uuid4().hex)
    else:
        state = engine.research_status(args.run)
        if op == "status":
            return state
        if op in ("audit", "report", "usage"):
            return getattr(engine, "research_" + op)(args.run)
        if op in ("pause", "cancel") or (op == "continue" and state["state"] == "paused"):
            action = op if op in ("pause", "cancel") else "resume"
            state = engine.research_control(args.run, state["version"], uuid4().hex,
                                            action, args.reason or "Continue reviewed study")
        if op in ("approve", "reject", "retry"):
            state = engine.decide(args.run, state["version"], uuid4().hex, op, args.reason)
    rid = state["run_id"]
    print(json.dumps({"run_id": rid}), flush=True)
    if state["state"] == "ready":
        if state["workflow"] == "operator-project-v1":
            config = registry
        elif not config.exists():
            config.write_text(json.dumps(configuration()))
        state = advance(engine, rid, config)
    result = summary(state)
    if state["state"] == "stopped" and state["history"] and state["history"][-1]["action"] == "stop":
        result["reason"] = engine.research_export(rid)["artifacts"][state["history"][-1]["id"]]["reason"]
    if state["state"] == "completed":
        result.update(engine.research_report(rid))
        if state["workflow"] == "operator-project-v1":
            result["outcome"] = engine.research_export(rid)["artifacts"][state["history"][-1]["id"]]["outcome"]
    return result


def main(args):
    def interrupt(*_):
        raise KeyboardInterrupt

    old = signal.signal(signal.SIGTERM, interrupt)
    try:
        with TemporaryDirectory() as folder:
            print(json.dumps(run(args, Path(folder)), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, RuntimeError, OSError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
    finally:
        signal.signal(signal.SIGTERM, old)

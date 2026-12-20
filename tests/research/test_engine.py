import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from oggi.agents.research import Engine, Stage, Workflow
from oggi.agents.research.worker import work

EXAMPLE = Path(__file__).resolve().parent / "examples" / "compression.json"


def key():
    return uuid4().hex


@pytest.fixture
def engine(tmp_path):
    return Engine(tmp_path)


def submit(engine, run_id, action="advance"):
    stage = engine.research_status(run_id)["stage"]
    job = engine.task_claim(run_id, stage, key())
    result = {field: "example" for field in job["contract"]["required"]}
    if "evidence_ids" in result:
        ids = {item["stage"]: item["id"] for item in job["history"]}
        result["evidence_ids"] = [ids["experiment"], ids["validate"]]
    return engine.task_submit(run_id, job["token"], key(), result, action)


def test_concurrent_and_idempotent(engine, tmp_path):
    run = engine.research_create("Which model?", "create")
    rid = run["run_id"]

    def claim(i):
        try:
            return Engine(tmp_path).task_claim(rid, str(i), f"claim-{i}")
        except ValueError:
            return None

    with ThreadPoolExecutor(6) as pool:
        claims = [x for x in pool.map(claim, range(8)) if x]
    assert len(claims) == 1
    job = claims[0]
    assert claim(job["owner"]) == job
    assert engine.research_create("Which model?", "create") == run
    with pytest.raises(ValueError, match="request_id"):
        engine.research_create("different", "create")
    assert "token" not in engine.research_status(rid)
    assert job["token"] not in json.dumps(engine.research_export(rid))
    assert len(engine.research_events(rid)["events"]) == 2


def test_checkpoint_and_resume(engine):
    rid = engine.research_create("q", key())["run_id"]
    submit(engine, rid)
    s = submit(engine, rid)
    assert s["state"] == "checkpoint"
    with pytest.raises(ValueError):
        engine.task_claim(rid, "x", key())
    with pytest.raises(ValueError, match="Version"):
        engine.decide(rid, 0, key(), "approve", "test")
    paused = engine.research_control(rid, s["version"], key(), "pause", "waiting")
    back = engine.research_control(rid, paused["version"], key(), "resume", "done")
    assert back["state"] == "checkpoint"
    engine.decide(rid, back["version"], key(), "approve", "ready")
    submit(engine, rid)
    with pytest.raises(ValueError, match="reviewer"):
        engine.task_claim(rid, "experiment", key())
    revised = submit(engine, rid, "revise")
    assert revised["stage"] == "design"
    assert submit(engine, rid)["state"] == "checkpoint"


def test_expired_lease_and_reconciliation(engine, monkeypatch):
    rid = engine.research_create("q", key())["run_id"]
    monkeypatch.setattr("oggi.agents.research.engine.time.time", lambda: 10)
    old = engine.task_claim(rid, "first", key(), 5)
    hb = engine.task_heartbeat(rid, old["token"], key(), 8)
    assert hb["expires_at"] == 18
    monkeypatch.setattr("oggi.agents.research.engine.time.time", lambda: 19)
    assert engine.research_status(rid)["lease_expired"]
    with pytest.raises(ValueError):
        engine.task_claim(rid, "other", key())
    engine.decide(rid, hb["version"], key(), "retry", "no active job")
    new = engine.task_claim(rid, "other", key())
    with pytest.raises(ValueError, match="lease"):
        engine.task_submit(rid, old["token"], key(), {"reason": "late"}, "stop")
    assert (
        engine.task_submit(rid, new["token"], key(), {"reason": "insufficient data"}, "stop")[
            "state"
        ]
        == "stopped"
    )


def test_bounded_revision_and_frozen_validation(engine):
    rid = engine.research_create("q", key(), checkpoints=False, max_revisions=1)["run_id"]
    for _ in range(6):
        submit(engine, rid)
    revised = submit(engine, rid, "revise")
    assert revised["stage"] == "draft"
    submit(engine, rid)
    result = submit(engine, rid, "revise")
    assert result["state"] == "exhausted"
    assert [h["stage"] for h in result["history"]].count("validate") == 1


def test_evidence_and_rollback(engine):
    rid = engine.research_create("q", key(), checkpoints=False)["run_id"]
    for _ in range(5):
        submit(engine, rid)
    job = engine.task_claim(rid, "writer", key())
    req = key()
    for ids in ([], ["made-up"], [job["history"][0]["id"]]):
        with pytest.raises(ValueError):
            engine.task_submit(
                rid, job["token"], req, {"report": "x", "limitations": "y", "evidence_ids": ids}
            )
    assert len(engine.research_artifacts(rid)["artifacts"]) == 5
    assert engine.research_status(rid)["version"] == job["version"]
    ids = [item["id"] for item in job["history"]]
    kwargs = {
        "run_id": rid,
        "token": job["token"],
        "request_id": req,
        "result": {"report": "x", "limitations": "y", "evidence_ids": ids},
    }
    assert engine.task_submit(**kwargs) == engine.task_submit(**kwargs)
    assert len(engine.research_artifacts(rid)["artifacts"]) == 6


def test_native_custom_flow(tmp_path):
    flow = Workflow("custom", (Stage("measure", "Record observation", ("value",)),))
    rid = Engine(tmp_path, flow).research_create("q", key())["run_id"]
    e = Engine(tmp_path)
    job = e.task_claim(rid, "op", key())
    assert job["stage"] == "measure"
    result = e.task_submit(
        rid, job["token"], key(), {"value": 0}, usage={"model": "test", "input_tokens": 1}
    )
    assert result["state"] == "completed"
    aid = result["history"][0]["id"]
    assert e.research_read_artifact(rid, aid, limit=1)["next"] == 1
    assert e.research_events(rid, after=2)["events"][0]["usage"]["input_tokens"] == 1
    with pytest.raises(ValueError):
        e.research_read_artifact("other", aid)


def test_worker(engine):
    rid = engine.research_create("q", key(), checkpoints=False)["run_id"]
    status = work(engine, rid, EXAMPLE, 10)
    assert status["state"] == "completed"
    report = engine.research_export(rid)
    assert len(report["artifacts"]) == 7
    assert "Median bytes" in report["artifacts"][status["history"][-2]["id"]]["report"]


def test_adapter_failure(engine, tmp_path):
    rid = engine.research_create("q", key())["run_id"]
    conf = tmp_path / "worker.json"
    conf.write_text(
        json.dumps(
            {"roles": {"scope": {"agent": "broken", "argv": [sys.executable, "-c", "exit(2)"]}}}
        )
    )
    with pytest.raises(RuntimeError, match="adapter failed"):
        work(engine, rid, conf)
    s = engine.research_status(rid)
    assert s["state"] == "paused"
    assert (
        engine.research_control(rid, s["version"], key(), "resume", "check")["state"] == "reconcile"
    )
    assert not engine.research_artifacts(rid)["artifacts"]


def test_budget_and_cancellation(engine):
    rid = engine.research_create("q", key(), max_attempts=1)["run_id"]
    assert submit(engine, rid)["state"] == "exhausted"
    rid = engine.research_create("q", key())["run_id"]
    job = engine.task_claim(rid, "agent", key())
    engine.research_control(rid, job["version"], key(), "cancel", "operator")
    with pytest.raises(ValueError):
        engine.task_heartbeat(rid, job["token"], key())


def test_missing_usage_is_distinct_from_zero(engine):
    rid = engine.research_create("question", key())["run_id"]
    job = engine.task_claim(rid, "agent", key())
    engine.task_submit(
        rid, job["token"], key(), {"reason": "missing data"}, "stop", usage={"input_tokens": 0}
    )
    row = engine.research_usage(rid)["agents"][0]
    assert row["reported"] == {"input_tokens": 0}
    assert row["missing"] == {"output_tokens": 1, "cost_usd": 1}

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from oggi.agents.research import Engine
from oggi.agents.research.worker import supervise, work

CONFIG = Path(__file__).resolve().parent / "examples" / "comparison.json"


@pytest.fixture
def study(tmp_path):
    engine = Engine(tmp_path)
    run = engine.research_create(
        "Compare methods", "init", profile="discovery", checkpoints=False, budget_usd=0
    )
    return engine, run["run_id"]


def claim(e, rid):
    return e.task_claim(rid, "test", uuid4().hex, reserve_usd=0)


def test_watch_restart_and_audit(study, tmp_path):
    e, rid = study
    second = e.research_create("second", "second", profile="discovery", checkpoints=False)["run_id"]
    supervise(e, [rid, second], CONFIG, poll=0.1, once=True)
    assert e.research_status(second)["stage"] == "protocol"
    e = Engine(tmp_path)
    s = work(e, rid, CONFIG, 18)
    assert s["stage"] == "audit"
    assert s["revisions"] == 2
    stages = [x["stage"] for x in s["history"]]
    assert stages.count("validate") == 1
    assert stages.count("draft") == 2
    assert "supplement" in stages
    task = claim(e, rid)
    audit = dict(
        replay_scores={"fabricated": 1},
        protocol_check=True,
        source_check=True,
        method_check=True,
        notes="check",
    )
    with pytest.raises(ValueError, match="Reproduction"):
        e._runner_submit(rid, task["token"], "audit", audit)
    audit["replay_scores"] = e.research_export(rid)["artifacts"][s["frozen"]["experiment"]][
        "scores"
    ]
    audit["source_check"] = False
    with pytest.raises(ValueError, match="Audit"):
        e._runner_submit(rid, task["token"], "audit", audit)
    audit["source_check"] = True
    with pytest.raises(ValueError, match="Trusted runner"):
        e.task_submit(rid, task["token"], "untrusted", audit)
    assert e._runner_submit(rid, task["token"], "audit", audit)["state"] == "completed"


def test_reject_leakage_and_partial_pilot(study):
    e, rid = study
    work(e, rid, CONFIG)
    job = claim(e, rid)
    protocol = dict(
        metric="duration",
        direction="min",
        min_gain=0,
        baseline="B",
        controls="fixed",
        splits={"pilot": ["p", "q"], "development": ["1", "2"], "validation": ["2", "3"]},
    )
    with pytest.raises(ValueError, match="Overlapping"):
        e.task_submit(rid, job["token"], "pro", protocol)
    protocol["splits"]["validation"] = ["3", "4"]
    e.task_submit(rid, job["token"], "pro", protocol)
    work(e, rid, CONFIG)
    job = claim(e, rid)
    data = {arm: {"p": 3, "q": 2} for arm in ["B", *job["arms"]]}
    del data["B"]["q"]
    with pytest.raises(ValueError, match="Paired"):
        e.task_submit(rid, job["token"], "partial", {"scores": data, "provenance": "sample"})
    data["B"]["q"] = 2
    s = e.task_submit(rid, job["token"], "partial", {"scores": data, "provenance": "sample"})
    assert s["stage"] == "ideas" and s["finding"] == "no pilot survivor"


def test_negative_confirmation(study):
    e, rid = study
    s = work(e, rid, CONFIG, 12)
    assert s["stage"] == "validate"
    job = claim(e, rid)
    protocol = e.research_export(rid)["artifacts"][s["frozen"]["protocol"]]
    scores = {
        name: dict.fromkeys(protocol["splits"]["validation"], 10)
        for name in (protocol["baseline"], s["winner"])
    }
    result = {"scores": scores, "limitations": "low power", "provenance": "fixture"}
    status = e.task_submit(rid, job["token"], "negative", result)
    assert status["finding"] == "not replicated" and status["stage"] == "draft"


def test_billing_and_reservations(tmp_path):
    e = Engine(tmp_path)
    rid = e.research_create(
        "q", "init", prices={"x": {"input": 2, "output": 6, "cached": 1}}, budget_usd=0.01
    )["run_id"]
    with pytest.raises(ValueError, match="reservation"):
        e.task_claim(rid, "agent", "c")
    with pytest.raises(ValueError, match="budget"):
        e.task_claim(rid, "agent", "c", reserve_usd=0.02)
    job = e.task_claim(rid, "agent", "c", reserve_usd=0.01)
    assert e.research_usage(rid)["remaining_usd"] == 0
    usage = dict(model="x", input_tokens=2000, cached_tokens=1000, output_tokens=500)
    for _ in range(2):
        e.task_fail(rid, job["token"], "fail", "response truncated", usage)
    s = e.research_usage(rid)
    assert s["estimated_usd"] == 0.006 and s["remaining_usd"] == 0.004
    assert len(s["records"]) == 1 and s["records"][0]["status"] == "failed"
    assert s["agents"][0]["submissions"] == 0
    e.research_control(rid, 3, "resume", "resume", "checked")
    e.decide(rid, 4, "retry", "retry", "job stopped")
    with pytest.raises(ValueError, match="budget"):
        e.task_claim(rid, "agent", "c2", reserve_usd=0.005)
    job = e.task_claim(rid, "agent", "c2", reserve_usd=0.004)
    e.task_fail(rid, job["token"], "fail2", "usage missing")
    assert e.research_usage(rid)["unsettled_usd"] == 0.004


def test_cancel_running_adapter(tmp_path):
    e = Engine(tmp_path)
    rid = e.research_create("q", "init")["run_id"]
    cfg = tmp_path / "slow.json"
    cfg.write_text(
        json.dumps(
            {
                "roles": {
                    "scope": {
                        "agent": "a",
                        "argv": [sys.executable, "-c", "import time;time.sleep(30)"],
                    }
                }
            }
        )
    )
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(work, e, rid, cfg)
        for _ in range(100):
            state = e.research_status(rid)
            if state["state"] == "running":
                break
            time.sleep(0.01)
        e.research_control(rid, state["version"], "stop", "cancel", "cancel local job")
        with pytest.raises(RuntimeError):
            future.result(timeout=5)
    assert e.research_status(rid)["state"] == "cancelled"
    assert e.research_usage(rid)["records"][0]["status"] == "interrupted"


def test_statement_correction_and_budget(study):
    e, rid = study
    job = claim(e, rid)
    with pytest.raises(ValueError):
        e.account(rid, job["version"], "denied", "settle", 0.01, "not final", 1)
    s = e.task_fail(rid, job["token"], "failed", "unknown usage")
    s = e.account(rid, s["version"], "reconcile", "settle", 0.01, "provider statement", 1)
    e.account(rid, s["version"], "budget", "budget", 0.10, "additional budget")
    assert e.research_usage(rid)["remaining_usd"] == 0.09
    assert e.research_events(rid)["events"][-2]["previous_usage"] == {}


def test_end_to_end_report(study):
    e, rid = study
    run = work(e, rid, CONFIG, 30)
    assert run["state"] == "completed"
    md = e.research_report(rid)["markdown"]
    assert "## Audit" in md and "## Evidence index" in md and run["winner"] in md
    assert md.count("| validate |") == 1 and "Reversed input" in md
    assert e.research_usage(rid)["unknown_cost_attempts"] == 0


def test_event_poll(study):
    engine, rid = study
    assert engine.research_wait(rid, 0, timeout=0)["events"][0]["version"] == 1
    assert engine.research_wait(rid, 1, timeout=0) == {"events": []}
    with pytest.raises(ValueError):
        engine.research_wait(rid, 1, timeout=100)

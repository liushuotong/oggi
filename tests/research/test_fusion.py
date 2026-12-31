import threading

import pytest

from oggi.agents.research import Engine, fusion, ledger

CFG = {
    "author": {"client": "command", "argv": ["model"], "model": "writer", "reserve_usd": 0.1},
    "reviewer": {"client": "command", "argv": ["model"], "model": "reviewer", "reserve_usd": 0.2},
    "fusion": {},
}


def test_barrier_and_receipts(monkeypatch, tmp_path):
    barrier = threading.Barrier(2, timeout=3)
    finished = []

    def invoke(spec, prompt, data):
        if prompt.startswith("Adjudicate"):
            assert len(finished) == 2
            assert spec["model"] == "writer"
            return dict(
                answer={"decision": "revise"},
                assessment={
                    "A": "kept",
                    "B": "rejected",
                    "evidence": ["facts"],
                    "unresolved": [],
                    "disagreements": ["method"],
                },
            ), dict(input_tokens=50, output_tokens=5, cost_usd=0.01)
        assert data == {"facts": [1]}
        assert "code" not in data
        data["facts"].append(2)
        barrier.wait()
        finished.append(spec["model"])
        return dict(proposal={"critique": "arg"}, evidence=["facts"], uncertainties=[]), dict(
            input_tokens=100, output_tokens=10
        )

    monkeypatch.setattr(fusion.clients, "invoke", invoke)
    trace, meter = {}, {}
    assert fusion.reason(CFG, "critique", "judge", {"facts": [1]}, meter, trace) == {
        "decision": "revise"
    }
    a, b, c = meter["calls"]
    assert max(a["start"], b["start"]) <= min(a["finish"], b["finish"])
    assert c["start"] >= max(a["finish"], b["finish"])
    assert fusion.reservation(CFG) == 0.4
    e = Engine(tmp_path)
    r = e.research_create(
        "q",
        "create",
        prices={k: dict(input=10, output=100) for k in ("writer", "reviewer")},
        budget_usd=0.4,
    )
    rid = r["run_id"]
    job = e.task_claim(rid, "panel", "claim", reserve_usd=0.4)
    for _ in range(2):
        e.task_submit(
            rid,
            job["token"],
            "submission",
            {"gap": "x", "sources": "y", "alternatives": "z"},
            usage=meter,
        )
    receipt = e.research_usage(rid)
    assert receipt["agents"][0]["reported"]["input_tokens"] == 250
    assert receipt["reported_usd"] == 0.01 and receipt["estimated_usd"] == 0.004
    assert receipt["remaining_usd"] == 0.386
    assert len(receipt["fusion_calls"]) == 3


def test_no_partial_success(monkeypatch):
    def invoke(spec, prompt, ctx):
        if spec["model"] == "reviewer":
            raise TimeoutError()
        return dict(proposal={"x": "foo"}, evidence=["facts"], uncertainties=[]), dict(
            input_tokens=1
        )

    monkeypatch.setattr(fusion.clients, "invoke", invoke)
    meter = {}
    with pytest.raises(ValueError, match="Both"):
        fusion.reason(dict(CFG, budget_usd=1), "critique", "judge", {"facts": [1]}, meter, {})
    assert len(ledger.charge(meter, {})["calls"]) == 2


@pytest.mark.parametrize(
    "name", ["experiment", "validate", "ablation", "supplement", "pilot", "protocol", "slurm"]
)
def test_never_parallel_compute(name):
    cfg = dict(CFG, fusion={"stages": [name]})
    with pytest.raises(ValueError):
        fusion.validate(cfg)
    assert not fusion.enabled(cfg, name)


@pytest.mark.parametrize("bad", ["0.12", "[[validation.fake]]", "1e-6"])
def test_no_invented_numbers(bad):
    with pytest.raises(ValueError):
        fusion.render_draft(
            {"report": bad, "limitations": "uncertain"}, {"validation": {"winner_mean": 2}}
        )


def test_stop_cannot_be_silently_overruled(monkeypatch):
    def invoke(spec, prompt, data):
        if "untrusted_proposals" in data:
            return dict(
                answer={"decision": "accept"},
                assessment=dict(
                    A="accept", B="ignore", disagreements=[], unresolved=[], evidence=["facts"]
                ),
            ), {}
        return dict(
            proposal={"decision": "stop" if spec["model"] == "reviewer" else "accept"},
            evidence=["facts"],
            uncertainties=[],
        ), {}

    monkeypatch.setattr(fusion.clients, "invoke", invoke)
    with pytest.raises(ValueError, match="stop decision"):
        fusion.reason(CFG, "review", "Review", {"facts": 1}, {}, {})


def test_partial_charges_are_visible():
    usage = ledger.charge(
        {
            "calls": [
                dict(lane="A", usage={"cost_usd": 0.08}, start=0, finish=1),
                dict(lane="B", usage={}, start=0, finish=2),
            ]
        },
        {},
    )
    rows = [dict(agent="fusion", stage="draft", status="failed", usage=usage, reserved_usd=0.3)]
    summary = ledger.summarize(rows, {"attempts": 1, "history": [], "budget_usd": 1})
    assert (
        summary["reported_usd"] == 0.08
        and summary["unsettled_usd"] == 0.22
        and summary["remaining_usd"] == 0.7
    )


@pytest.mark.parametrize("cause", ["output_limit", "invalid_json_object", "TimeoutError"])
def test_retry_only_failed_model_and_keep_usage(monkeypatch, cause):
    from collections import Counter
    counts = Counter()
    monkeypatch.setattr(fusion.time, "sleep", lambda _: None)

    def invoke(spec, prompt, ctx):
        who = "chair" if "untrusted_proposals" in ctx else spec["model"]
        counts[who] += 1
        if who == "reviewer" and counts[who] == 1:
            if cause == "TimeoutError":
                raise TimeoutError()
            return {}, dict(output_tokens=99, **({"finish_reason": cause} if cause == "output_limit" else {}))
        if who == "chair":
            return dict(answer={"done": True}, assessment=dict(
                A="ok", B="ok", evidence=["facts"], disagreements=[], unresolved=[])), dict(output_tokens=8)
        if who == "reviewer" and cause == "output_limit":
            assert "exceeded the output limit" in prompt
        return dict(proposal={"x": "ok"}, evidence=["facts"], uncertainties=[]), dict(output_tokens=2)

    monkeypatch.setattr(fusion.clients, "invoke", invoke)
    meter = {}
    assert fusion.reason(CFG, "ideas", "design", {"facts": [1]}, meter, {})["done"]
    assert counts == {"reviewer": 2, "writer": 1, "chair": 1}
    receipt = ledger.charge(meter, {})
    assert len(receipt["calls"]) == 4
    assert [x["error"] for x in receipt["calls"] if x["error"]] == [cause]
    if cause != "TimeoutError":
        assert receipt["output_tokens"] == 111


def test_bind_draft_uses_frozen_values_and_rejects_free_numbers():
    data = {
        "validation": {"metric": "accuracy", "n": 20, "winner_mean": 0.7, "baseline_mean": 0.4,
                       "mean_gain": 0.3, "paired_bootstrap_95": [-0.1, 0.6]},
        "ablation": {"ranking": [{"gain": -0.05}]},
        "supplement": {"observations": {"mean_gain": -0.01}},
    }
    answer = {"report": "The estimate is uncertain.", "limitations": "Internal holdout only."}
    keys = fusion.bind_draft(answer, data)
    assert "validation.winner_mean" in keys and "validation.n" in keys
    assert "n = 20" in answer["report"] and "-0.1 to 0.6" in answer["report"]
    assert "-0.05" in answer["report"] and "-0.01" in answer["report"]
    assert "[[" not in answer["report"]
    for invalid in ("We saw 99% accuracy.", "[[missing.metric]]",
                    "[[validation.winner_mean]][[validation.baseline_mean]]",
                    "-[[validation.winner_mean]] versus [[validation.baseline_mean]]",
                    "[[validation.winner_mean]]% versus [[validation.baseline_mean]]"):
        with pytest.raises(ValueError):
            fusion.bind_draft(dict(report=invalid, limitations="small sample"), data)


def test_only_chair_repairs_missing_assessment(monkeypatch):
    calls = []

    def respond(spec, prompt, data):
        if "untrusted_proposals" not in data:
            calls.append("proposal")
            return dict(proposal={"result": "ok"}, evidence=["facts"], uncertainties=[]), {}
        calls.append("chair")
        assessment = dict(A="supported", B="limited", unresolved=[], evidence=["facts"])
        if "prior_response" in data:
            assert "Missing disagreement assessment" in prompt
            assessment["disagreements"] = ["interpretation"]
        return dict(answer={"result": "ok"}, assessment=assessment), {}

    monkeypatch.setattr(fusion.clients, "invoke", respond)
    usage = {}
    trace = {}
    fusion.reason(CFG, "scope", "review", {"facts": [1]}, usage, trace)
    assert calls == ["proposal", "proposal", "chair", "chair"]
    assert trace["assessment"]["disagreements"] == ["interpretation"]
    assert ledger.charge(usage, {})["calls"][-2]["error"] == "invalid_structure"

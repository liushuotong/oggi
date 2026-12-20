import json
import threading

import pytest

from oggi.agents.research import auto, clients, fusion, ledger


def panel(n):
    names = ["author", "reviewer"] + [f"route{i}" for i in range(2, n)]
    specs = {
        k: dict(client="command", argv=["model"], model="test-" + str(i), reserve_usd=0.1) for i, k in enumerate(names)
    }
    return dict(
        author=specs.pop("author"),
        reviewer=specs.pop("reviewer"),
        models=specs,
        fusion=dict(members=names, chair=names[-1], max_parallel=3),
    )


def choice(ctx):
    labels = ctx["untrusted_proposals"]
    return {
        "answer": {"decision": "advance"},
        "assessment": {
            **dict.fromkeys(labels, "kept"),
            "disagreements": [],
            "unresolved": [],
            "evidence": ["x"],
        },
    }


@pytest.mark.parametrize("size", [3, 5, 28])
def test_variable_width(size, monkeypatch):
    cfg = panel(size)
    barrier = threading.Barrier(3, timeout=4)
    entered = []

    def fake(spec, prompt, data):
        if "primary" in data:
            assert len(entered) == size
            assert spec["model"] == f"test-{size - 1}"
            return choice(data), dict(input_tokens=2, cost_usd=0.02)
        entered.append(spec["model"])
        if len(entered) <= 3:
            barrier.wait()
        return dict(proposal={"test": 1}, evidence=["x"], uncertainties=[]), dict(
            input_tokens=1, cost_usd=0.01
        )

    monkeypatch.setattr(clients, "invoke", fake)
    trace, meter = {}, {}
    fusion.reason(cfg, "scope", "select", {"x": 1}, meter, trace)
    assert len(trace["proposals"]) == size
    assert len(set(entered)) == size
    u = ledger.charge(meter, {})
    assert len(u["calls"]) == size + 1
    assert u["input_tokens"] == size + 2
    assert u["cost_usd"] == pytest.approx((size + 2) * 0.01)
    assert fusion.reservation(cfg) == pytest.approx(0.1 * (size + 1))


def test_outage_requires_quorum(monkeypatch):
    cfg = panel(4)
    cfg["fusion"]["optional"] = ["route2"]
    cfg["models"]["route2"] = dict(client="api", model="optional", url_env="OPTIONAL_URL")

    def fake(spec, prompt, data):
        if spec["client"] == "api":
            raise clients.Unavailable("missing_api_environment")
        if "primary" in data:
            assert len(data["untrusted_proposals"]) == 3
            return choice(data), {}
        return dict(proposal=dict(decision="advance"), evidence=["x"], uncertainties=[]), {}

    monkeypatch.setattr(clients, "invoke", fake)
    trace, meter = {}, {}
    fusion.reason(cfg, "critique", "assess", {"x": 1}, meter, trace)
    assert trace["skipped"] == {"route2": "missing_api_environment"}
    assert len(ledger.charge(meter, {})["calls"]) == 5
    cfg["fusion"]["min_success"] = 4
    with pytest.raises(ValueError, match="Insufficient"):
        fusion.reason(cfg, "critique", "assess", {"x": 1}, {}, {})
    cfg["fusion"]["optional"] = []
    with pytest.raises(ValueError, match="required"):
        fusion.reason(cfg, "critique", "assess", {"x": 1}, {}, {})


def test_third_proposal_must_be_addressed(monkeypatch):
    cfg = panel(3)

    def fake(spec, prompt, data):
        if "primary" in data:
            obj = choice(data)
            del obj["assessment"]["C"]
            return obj, {}
        return dict(proposal={"valid": True}, evidence=["x"], uncertainties=[]), {}

    monkeypatch.setattr(clients, "invoke", fake)
    with pytest.raises(ValueError, match="every proposal"):
        fusion.reason(cfg, "review", "assess", {"x": 1}, {}, {})


def test_stage_override_and_api(tmp_path, monkeypatch):
    cfg = panel(3)
    cfg["root"] = "."
    cfg["models"]["route2"] = dict(
        client="api",
        model="test",
        url_env="LOCAL_URL",
        key_env="LOCAL_KEY",
        protocol="responses",
        reserve_usd=0.25,
    )
    cfg["fusion"]["overrides"] = {"draft": dict(members=["author", "reviewer"], chair="author")}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg))
    cfg = auto.settings(path)
    roles = auto.adapters(path, cfg)
    assert roles["draft"]["reserve_usd"] == 0.3 and roles["scope"]["reserve_usd"] == 0.7
    assert "LOCAL_KEY" not in roles["draft"]["env_vars"]
    assert "LOCAL_KEY" in roles["ideas"]["env_vars"]
    assert "LOCAL_KEY" not in roles["validate"]["env_vars"]
    monkeypatch.setenv("LOCAL_URL", "http://localhost:1234")
    monkeypatch.setenv("LOCAL_KEY", "fake")

    def complete(system, data, env):
        assert env["OGGI_RESEARCH_PROVIDER"] == "responses"
        assert env["OGGI_RESEARCH_API_KEY"] == "fake" and "fake" not in data
        return {"decision": "ok"}, {}

    monkeypatch.setattr("oggi.agents.research.chat.complete", complete)
    assert clients.invoke(cfg["models"]["route2"], "instruction", {})[0] == dict(decision="ok")


def test_duplicate_route_rejected():
    cfg = panel(3)
    cfg["models"]["route2"] = cfg["author"]
    with pytest.raises(ValueError, match="Duplicate"):
        fusion.validate(cfg)

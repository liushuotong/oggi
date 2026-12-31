import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
from oggi.agents.agents.conversation import Session
from oggi.agents.analysis_dag.plan import step, validate
from oggi.agents.execution.executor import execute
from oggi.agents.execution.results import preview
from oggi.agents.research import Engine, auto, command, worker


def setup_table(root):
    (root / "data.csv").write_text("a,y\n" + "".join(f"{i},{i*2}\n" for i in range(60)))
    return ["start", "--data", "data.csv", "--question", "能否用 a 预测 y？"]


def test_chat_to_worker_and_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    cfg = json.loads((Path(__file__).parent / "examples/automation.json").read_text())
    cfg.update(search=False, full_text="off", references=[{"doi": "10.0000/example"}])
    (tmp_path / "oggi").mkdir()
    (tmp_path / "oggi/research.json").write_text(json.dumps(cfg))
    args = setup_table(tmp_path)
    # Stand-ins exercise both native CLI protocols and the actual subprocess boundary.
    for name in ("model-author", "model-reviewer"):
        tool = tmp_path / name
        tool.write_text('''#!/usr/bin/env python3
import json,sys
via_arg = len(sys.argv) > 2
prompt = str(sys.argv) if via_arg else sys.stdin.read()
if "Adjudicate" in prompt:
    value = dict(answer={"reason":"unsupported independent units"},assessment=dict(
        A="agree",B="agree",disagreements=[],unresolved=[],evidence=["table"]))
else:
    value = dict(proposal={"analysis":"test"},evidence=["table"],uncertainties=[])
answer = json.dumps(value)
print(json.dumps(dict(status="SUCCESS", response=answer)))
''')
        tool.chmod(0o755)
    import os
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    session = Session(tmp_path, lambda *a: None, mode="api")
    # This test inspects a plan before explicitly submitting it to the worker.
    # Open workspaces auto-execute by default and consume the pending plan.
    session.permission_policy.set_mode("standard")
    session.model = "fixture"
    session.api["base_url"] = "https://example.invalid"
    with patch("oggi.agents.llm.provider.completion", return_value=json.dumps(
            dict(action="plan", text="按独立样本验证", steps=[step("research", args)]))) as model:
        session.turn("用 data.csv 验证 a 能否预测 y")
        assert "research" in model.call_args.args[1][0]["content"]
    assert session.steps == validate([step("research", args)])
    assert not command.recent(tmp_path)
    path, record = execute(session.steps, tmp_path, Event(), lambda _: None)
    assert record["status"] == "completed", (path.parent / "01-research.log").read_text()
    assert "unsupported independent units" in preview(record, tmp_path, record["steps"][0]["stdout"])
    state, = command.recent(tmp_path)
    assert state["state"] == "stopped"
    with patch("oggi.agents.llm.provider.completion", return_value='{"action":"reply","text":"已停止"}') as model:
        other = Session(tmp_path, lambda *a: None, mode="api")
        other.model = "fixture"
        other.api["base_url"] = "https://example.invalid"
        other.turn("上次验证停在哪里？")
        assert state["run_id"] in model.call_args.args[1][-1]["content"]


def test_dedup_and_bounded_recovery(tmp_path, monkeypatch):
    setup_table(tmp_path)
    config = tmp_path / "models.json"
    config.write_text(json.dumps(dict(json.loads((Path(__file__).parent / "examples/automation.json").read_text()), root=str(tmp_path))))
    engine = Engine(tmp_path / "journal")
    state = auto.launch(engine, config, "Q", "data.csv", "a")
    rid = state["run_id"]
    with pytest.raises(ValueError, match=rid):
        auto.launch(engine, config, "Q", "data.csv", "b")
    def fail(*args):
        return {"error": "TimeoutError"}
    monkeypatch.setattr(worker, "execute", fail)
    monkeypatch.setattr(command.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError):
        command.advance(engine, rid, config)
    latest = Engine(tmp_path / "journal").research_status(rid)
    assert latest["state"] == "paused" and latest["attempts"] == 2
    with pytest.raises(ValueError, match="not ready"):
        engine.task_claim(rid, "second", "second")


def test_pending_side_effect_never_repeated(tmp_path, monkeypatch):
    engine = Engine(tmp_path)
    state = engine.research_create("Q", "start")
    rid = state["run_id"]
    engine.task_claim(rid, "worker", "claim")
    with patch.object(worker, "work") as work:
        assert command.advance(Engine(tmp_path), rid, None)["state"] == "running"
        work.assert_not_called()
    assert engine.research_status(rid)["attempts"] == 1


def test_only_explicit_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    with pytest.raises(ValueError, match="Configure"):
        command.configuration()
    directory = tmp_path / "oggi"
    directory.mkdir()
    cfg = json.loads((Path(__file__).parent / "examples/automation.json").read_text())
    (directory / "research.json").write_text(json.dumps(cfg))
    assert command.configuration()["reviewer"] == cfg["reviewer"]

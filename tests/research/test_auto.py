import json
from pathlib import Path

import pytest

from oggi.agents.research import Engine, auto, clients, experiment, slurm


def data(tmp_path):
    path = tmp_path / "numbers.csv"
    path.write_text("a,b,target\n" + "".join(f"{i},{i % 7},{i * 2}\n" for i in range(100)))
    return path


def test_table_contract(tmp_path):
    path = data(tmp_path)
    meta, rows = experiment.read_table(path)
    spec = {"target": "target", "features": ["a", "b"], "controls": "check", "metric": "mae"}
    plan = experiment.design(spec, meta, 36)
    assert len(set(sum(plan["splits"].values(), plan["train"]))) == 100
    codes = {"truth": "(X,y,Q)=>Q.map(r=>2*r[0])", "mean": experiment.MEAN}
    score = experiment.evaluate(rows, plan, "validation", codes)["scores"]
    assert max(score["truth"].values()) == 0
    assert experiment.summary(score, "mean", "truth", "mae")["mean_gain"] > 0
    assert experiment.controls(rows, plan, "development")["single_feature_ols_mae"]["a"] < 1e-8
    assert (
        experiment.predict(
            "(x,y,q)=>[typeof process,typeof require,typeof fetch]", [], [], [[0]] * 3
        )
        == ["undefined"] * 3
    )
    with pytest.raises(ValueError):
        experiment.design(dict(spec, features=["target"]), meta, 0)
    with pytest.raises(ValueError):
        experiment.evaluate(rows, plan, "pilot", {"bad": "()=>[]"})


def test_reject_escape_and_change(tmp_path):
    cfg = {"root": tmp_path}
    with pytest.raises(ValueError):
        auto.dataset(cfg, "/some/path")
    (tmp_path / "link").symlink_to(tmp_path.parent)
    with pytest.raises(ValueError):
        auto.dataset(cfg, "link")
    data(tmp_path)
    with pytest.raises(ValueError, match="changed"):
        auto.stage_result(
            {
                "stage": "scope",
                "question": "x",
                "inputs": {"data": "numbers.csv", "snapshot": "old"},
            },
            cfg,
            {},
        )


def test_model_separation_and_cli_events(tmp_path):
    cfg = json.loads((Path(__file__).parent / "examples/automation.json").read_text())
    cfg["author"] = cfg["reviewer"]
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg))
    with pytest.raises(ValueError):
        auto.settings(path)
    x, u = clients.parse("model", json.dumps({"response": {"ok": True}, "usage": {"input_tokens": 8}}))
    assert x == {"ok": True} and u["input_tokens"] == 8
    with pytest.raises(ValueError, match="Unexpected model"):
        clients.parse("model", '{"response": {}, "model":"other"}')


def test_reject_incomplete_command_reply():
    data, usage = clients.parse("model", '{"response":{"ok":true},"finish_reason":"max_tokens"}')
    assert not data and usage["finish_reason"] == "output_limit"


def test_slurm_recovery(tmp_path, monkeypatch):
    calls = []

    def command(argv):
        calls.append(argv[0])
        if argv[0] == "sbatch":
            Path(argv[-1]).write_text('{"result":{"observations":"pass"}}')
            return "678;local"
        if argv[0] == "squeue":
            return ""
        return "678|COMPLETED|0:0"

    monkeypatch.setattr(slurm, "command", command)
    cfg = tmp_path / "config.json"
    cfg.write_text('{"shared":".","script":"test.sh"}')
    (tmp_path / "test.sh").touch()
    packet = dict(run_id="b" * 32, history=[], version=1, stage="experiment")
    for _ in range(2):
        assert slurm.run(packet, cfg)["result"]["slurm_job_id"] == "678"
    assert calls.count("sbatch") == 1
    with pytest.raises(ValueError):
        slurm.run(dict(packet, stage="malformed"), cfg)
    assert calls.count("sbatch") == 1


@pytest.mark.parametrize("parallel", [False, True])
def test_all_stage_adapters_with_isolated_inference(tmp_path, monkeypatch, parallel):
    from oggi.agents.research import literature
    from oggi.agents.research.worker import _packet

    cfg = json.loads((Path(__file__).parent / "examples/automation.json").read_text())
    cfg["checkpoints"] = False
    if not parallel:
        del cfg["fusion"]
    measurements = []
    original = experiment.evaluate

    def count(*args, **kwargs):
        measurements.append(args[2])
        return original(*args, **kwargs)

    monkeypatch.setattr(experiment, "evaluate", count)
    file = tmp_path / "config.json"
    file.write_text(json.dumps(cfg))
    data(tmp_path)
    e = Engine(tmp_path / "home")
    run = auto.launch(e, file, "Can we estimate target?", "numbers.csv", "launch")
    rid = run["run_id"]
    monkeypatch.setattr(
        literature, "search", lambda query: [{"doi": "10.0000/one", "title": "Test"}]
    )
    monkeypatch.setattr(literature, "verify", lambda item: True)

    def fake_model(spec, instruction, ctx):
        assert "rows" not in ctx
        chair = instruction.startswith("Adjudicate")
        if "independent proposal" in instruction and not chair:
            assert "untrusted_proposals" not in ctx
            refs = [k for k, v in ctx.items() if k != "question" and v is not None]
            return dict(proposal={"argument": "example"}, evidence=refs, uncertainties=[]), {
                "model": spec["model"]
            }
        if chair:
            assert set(ctx["untrusted_proposals"]) == {"A", "B"}
            instruction = instruction.split("original contract: ")[1]
        if instruction.startswith("Select"):
            answer = dict(
                target="target",
                features=["a", "b"],
                metric="mae",
                controls="test",
                sources=["10.0000/one"],
                gap="test",
                alternatives="unknown",
            )
        elif instruction.startswith("Design"):
            answer = dict(
                rationale="test",
                candidates=[
                    dict(
                        id=str(k),
                        hypothesis="test",
                        falsifier="zero",
                        removed="slope",
                        code=f"(x,y,q)=>q.map(r=>r[0]*{k})",
                        ablation="(x,y,q)=>q.map(()=>0)",
                    )
                    for k in (1.9, 2)
                ],
            )
        elif instruction.startswith("Independently assess"):
            answer = dict(assessment="ok", risks="uncertain", decision="advance")
        elif instruction.startswith("Check for"):
            answer = dict(rationale="ok", limitations="uncertain", decision="advance")
        elif instruction.startswith("Write"):
            answer = dict(
                report="[[validation.winner_mean]] versus [[validation.baseline_mean]]"
                if chair
                else "test",
                limitations="limited",
            )
        elif instruction.startswith("Independently audit"):
            answer = dict(assessment="ok", risks="test", decision="accept")
        elif instruction.startswith("Act"):
            answer = dict(assessment="ok", unresolved="test", decision="accept")
        elif instruction.startswith("Final audit"):
            answer = dict(notes="test", method_check=True)
        else:
            raise AssertionError(instruction)
        if chair:
            answer = dict(
                answer=answer,
                assessment=dict(
                    A="agree",
                    B="agree",
                    disagreements=[],
                    unresolved=[],
                    evidence=ctx["untrusted_proposals"]["A"]["evidence"],
                ),
            )
        return answer, {"model": spec["model"]}

    monkeypatch.setattr(clients, "invoke", fake_model)
    current = auto.settings(file)
    for n in range(20):
        if run["state"] != "ready":
            break
        job = e.task_claim(rid, run["stage"], f"c{n}")
        usage = {}
        response = auto.stage_result(_packet(e, job), current, usage)
        if n == 0:
            with pytest.raises(ValueError, match="Trusted runner"):
                e.task_submit(rid, job["token"], "untrusted", response["result"])
        run = e._runner_submit(
            rid, job["token"], f"s{n}", usage=response.pop("usage", usage), **response
        )
    assert run["state"] == "completed" and run["winner"] == "2"
    assert measurements == [
        "preflight",
        "preflight",
        "pilot",
        "development",
        "development",
        "validation",
        "development",
    ]
    exported = e.research_export(rid)
    draft=exported["artifacts"][next(h["id"] for h in run["history"] if h["stage"]=="draft")]
    assert "[[validation.winner_mean]]" in draft["_metric_template"]["report"]
    assert "[[" not in draft["report"]
    if not parallel:
        assert "Internal holdout" in draft["report"]
    assert len(exported["usage"]["fusion_calls"]) == (18 if parallel else 0)
    assert ("Evidence reconciliation" in e.research_report(rid)["markdown"]) == parallel
    assert len(experiment.replay(exported, tmp_path / "numbers.csv")["verified"]) == 3
    exported["artifacts"][run["frozen"]["experiment"]]["scores"]["2"] = {}
    with pytest.raises(ValueError, match="Replay mismatch"):
        experiment.replay(exported, tmp_path / "numbers.csv")


def test_invalid_code_returns_for_repair(tmp_path):
    engine = Engine(tmp_path)
    rid = engine.research_create("test", "c", profile="discovery", checkpoints=False)["run_id"]
    for i, result in enumerate(
        [
            dict(sources=["s"], gap="g", alternatives="a"),
            dict(
                metric="mae",
                direction="min",
                min_gain=0,
                controls="c",
                baseline="x",
                splits=dict(pilot=["a", "b"], development=["c", "d"], validation=["e", "f"]),
            ),
            dict(
                rationale="test",
                engineering_error="not executable",
                candidates=[dict(id=k, hypothesis="t", falsifier="f") for k in ["a", "b"]],
            ),
        ]
    ):
        task = engine.task_claim(rid, "a", f"a{i}")
        state = engine.task_submit(rid, task["token"], f"submit{i}", result)
    assert state["stage"] == "ideas" and state["revisions"] == 1


def test_primary_and_secondary_stay_distinct():
    summary = auto.measured_results({
        "scores": {"constant": {"a": 0, "b": 0, "c": 0, "d": 1}},
        "_evaluation": {"reference": "constant"},
        "secondary": {"constant": {"balanced_accuracy": 0.5}},
    }, "accuracy")
    assert summary["primary"] == {"constant": {"n": 4, "correct": 1, "accuracy": 0.25}}
    assert summary["secondary"]["constant"]["balanced_accuracy"] == 0.5
    assert "a" not in summary["primary"]["constant"]

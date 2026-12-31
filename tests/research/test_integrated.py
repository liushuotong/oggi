import hashlib
import json
from types import SimpleNamespace

import pytest

from oggi.agents.research import (
    Engine,
    benchmark,
    cluster,
    evidence,
    experiment,
    integrity,
    repository,
)


def test_training_or_group_leakage():
    proto = {"train": ["u", "v"], "splits": {"validation": ["x", "y"], "pilot": ["q", "r"]}}
    integrity.split_check(proto)
    with pytest.raises(ValueError, match="Overlapping"):
        integrity.split_check(dict(proto, train=["u", "x"]))
    groups = {x: x for x in "uvxyqr"}
    groups["u"] = "y"
    with pytest.raises(ValueError, match="crosses"):
        integrity.split_check(dict(proto, groups=groups))


def test_independent_statistics_and_text():
    p = {
        "metric": "mae",
        "baseline": "ref",
        "direction": "min",
        "splits": {"validation": ["a", "b"]},
    }
    scores = {"ref": {"a": 2, "b": 1}, "m": {"a": 1, "b": 0.5}}
    v = {"scores": scores, "statistics": experiment.summary(scores, "ref", "m", "mae")}
    assert integrity.validation(p, "m", v)
    with pytest.raises(ValueError, match="perfect"):
        integrity.check_text({"report": "The method has zero error."}, v)
    v["statistics"]["winner_mean"] = 999
    with pytest.raises(ValueError, match="disagrees"):
        integrity.validation(p, "m", v)


def test_recomputed_binding_cannot_cover_false_manuscript_numbers():
    from oggi.agents.research import fusion
    stats=experiment.summary({"ref":{"a":2,"b":1},"m":{"a":1,"b":0.5}},"ref","m","mae")
    validation={"statistics":stats}
    def sign(draft):
        draft["metric_bindings"]=integrity.digest(
            dict(report=draft["report"],limitations=draft["limitations"],statistics=stats))
    draft={"report":"Internal estimates are uncertain.","limitations":"Small test set."}
    fusion.bind_draft(draft,{"validation":stats})
    sign(draft)
    integrity.check_text(draft,validation)
    draft["report"]=draft["report"].replace("selected method 0.75","selected method 0.001")
    sign(draft)
    with pytest.raises(ValueError,match="disagree"):
        integrity.check_text(draft,validation)
    draft.pop("_metric_template")
    with pytest.raises(ValueError,match="reference recorded"):
        integrity.check_text(draft,validation)
    with pytest.raises(ValueError,match="reference recorded"):
        integrity.check_text({"report":"误差为0.001","limitations":"Small."},validation)


def test_false_draft_receipt(tmp_path):
    e = Engine(tmp_path)
    r = e.research_create("test", "create")
    rid = r["run_id"]
    claim = e.task_claim(rid, "person", "claim")
    e.task_submit(
        rid,
        claim["token"],
        "submit",
        dict(gap="problem", sources=["data"], alternatives=["chance"]),
    )
    s = e.research_export(rid)
    assert integrity.verify(s)["journal_digests"]
    s["artifacts"][s["run"]["history"][0]["id"]]["gap"] = "modified"
    with pytest.raises(ValueError, match="Replay mismatch"):
        integrity.verify(s)


def test_source_location(monkeypatch):
    data = b'<article><article-id pub-id-type="doi">10.1234/a</article-id><body><sec><title>Test</title><p>This is a full article limitation related to the current question.</p></sec></body></article>'
    monkeypatch.setattr(evidence, "resolve", lambda _: data)
    ref = evidence.enrich([{"doi": "10.1234/a"}], {"full_text": "required"}, "test")[0]
    evidence.check_comparison(
        {"prior_work": {"doi": "10.1234/a", "locator": "s1.p1", "difference": "new control"}}, [ref]
    )
    assert evidence.verify_record(ref, "test")
    with pytest.raises(ValueError):
        evidence.check_comparison(
            {"prior_work": {"doi": "10.1234/a", "locator": "s1.p9", "difference": "absent"}}, [ref]
        )
    with pytest.raises(ValueError):
        evidence.shortlist(data, "10.1234/b", "test")


def test_blind_commit_then_score(tmp_path):
    folder = tmp_path / "blind"
    folder.mkdir()
    items = {
        "a-train": [[[1], 1], [[2], 2], [[3], 3]],
        "a-queries": [[4], [5]],
        "a-private": [4, 5],
    }
    files = {}
    for name, content in items.items():
        blob = json.dumps(content).encode()
        files[name + ".json"] = hashlib.sha256(blob).hexdigest()
        if name != "a-private":
            (folder / (name + ".json")).write_bytes(blob)
    plan = {"tasks": [{"name": "a", "ntrain": 3, "ntest": 2}], "files": files, "criterion": "test"}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    entry = {"code": "(x,y,q)=>q.map(r=>r[0])", "ablation": "(x,y,q)=>q.map(()=>0)"}
    seal = benchmark.freeze(tmp_path, entry)
    (folder / "a-private.json").write_text(json.dumps(items["a-private"]))
    r = benchmark.unblind(tmp_path, seal)
    assert r["results"][0]["metrics"]["code"]["mae"] == 0
    with pytest.raises(FileExistsError):
        benchmark.freeze(tmp_path, entry)
    (tmp_path / "sealed.json").write_text("{}")
    with pytest.raises(ValueError, match="seal"):
        benchmark.unblind(tmp_path, seal)


def test_multifile_permissions(tmp_path):
    spec = {"files": ["a.py", "script.sh"], "editable": ["a.py"], "root": "."}
    for name in spec["files"]:
        (tmp_path / name).write_text("pass")
    file = tmp_path / "project.json"
    file.write_text(json.dumps(spec))
    _, source = repository.manifest(file)
    with pytest.raises(ValueError):
        repository.apply_changes(spec, source, {"script.sh": "echo wrong"})
    patched = repository.apply_changes(spec, source, {"a.py": "print(1)"})
    assert patched["a.py"] != source["a.py"] and (tmp_path / "a.py").read_text() == "pass"


def test_cluster_transport(tmp_path, monkeypatch):
    path = tmp_path / "cluster.json"
    path.write_text(
        json.dumps({"script": "task.sh", "root": "/shared/bench", "launcher": ["fake"]})
    )
    (tmp_path / "task.sh").write_text("#!/bin/bash\ntrue")
    packet = {"run_id": "7" * 32, "history": [], "inputs": {"q": "$(this_must_not_run)"}}
    script = cluster.script_for(packet, path)
    assert "this_must_not_run" not in script and "sbatch" in script and "sacct" in script
    output = cluster.payload(b'{"result":{"ok":true}}')

    def run(*a, **kw):
        return SimpleNamespace(
            stdout="ALT_JOB=9\nALT_STATE=9|COMPLETED|0:0|intel011|1|00:00:01|1G\nALT_RESULT="
            + output,
            returncode=0,
        )

    monkeypatch.setattr(cluster.subprocess, "run", run)
    assert cluster.run(packet, path)["result"]["scheduler"]["job"] == "9"


def test_preparation_and_training_control(tmp_path):
    from oggi.agents.research.paper import extra

    task = dict(
        name="set",
        target="y",
        features=["x", "z"],
        train="train.csv",
        test="test.csv",
        doi="10.1234/a",
        group="g",
        split="by group",
        title="title",
        url="https://example.com",
        description="description",
    )
    (tmp_path / "train.csv").write_text(
        "g,x,z,y\na,1,1,2\nb,2,3,4\nc,3,9,6\nd,4,1,8\ne,5,5,10\nf,6,2,12\ng,7,8,14\nh,8,9,16\ni,9,10,18\nj,10,3,20\n"
    )
    cfg = tmp_path / "manifest.json"
    cfg.write_text(json.dumps(dict(tasks=[task, dict(task, name="second")])))
    target = tmp_path / "study"
    (tmp_path / "test.csv").write_text("g,x,z,y\na,13,1,26\nx,14,1,28\n")
    with pytest.raises(ValueError, match="Repeated group"):
        benchmark.prepare_suite(cfg, target)
    (tmp_path / "test.csv").write_text("g,x,z,y\nw,13,1,26\nx,14,1,28\n")
    assert benchmark.prepare_suite(cfg, target)["tasks"] == 2
    plan = json.loads((target / "plan.json").read_text())
    for path in (target / "blind").glob("*private*"):
        path.unlink()
    for kind in ("feature_drop", "permutation", "half_training", "reverse_order"):
        result = extra(target, plan, {"code": "(x,y,q)=>q.map(r=>2*r[0])"}, kind)
        assert result["results"]["study-1"]["mae"] == 0


def test_operator_project_access(tmp_path, monkeypatch):
    from oggi.agents.research import projects

    f = tmp_path / "registry.json"
    (tmp_path / "settings.json").write_text("{}")
    (tmp_path / "plan.json").write_text("{}")
    f.write_text(
        json.dumps(
            {
                "demo": {
                    "kind": "suite",
                    "question": "Q",
                    "config": "settings.json",
                    "manifest": "plan.json",
                }
            }
        )
    )
    e = Engine(tmp_path / "journal")
    run = projects.begin(e, f, "demo", "start")
    assert run["workflow"] == "operator-project-v1"
    rid = run["run_id"]
    job = e.task_claim(rid, "untrusted", "claim")
    with pytest.raises(ValueError, match="Trusted runner"):
        e.task_submit(rid, job["token"], "spoof", {"outcome": "pass"})
    (tmp_path / "plan.json").write_text('{"changed":true}')
    with pytest.raises(ValueError, match="Manifest"):
        projects.execute(job, f, tmp_path)


def test_metadata_cannot_support_invented_passage():
    from oggi.agents.research import evidence
    papers = [{"doi": "10.1234/a", "coverage": "metadata only"}]
    pair, = evidence.citation_options(papers)
    assert pair == {"doi": "10.1234/a", "locator": "metadata"}
    evidence.check_comparison({"prior_work": dict(pair, difference="limited to title")}, papers)
    with pytest.raises(ValueError, match="Unverified passage"):
        evidence.check_comparison({"prior_work": dict(pair, difference="claim", locator="s1.p2")}, papers)

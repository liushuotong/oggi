"""Precommitted cross-study evaluation. Inference never reads the answer files."""

import hashlib
import json
import math
import statistics as stats
from pathlib import Path

from .engine import encode, require
from .experiment import predict
from .integrity import digest


def read_file(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, "Changed benchmark input")
    return json.loads(raw)


def read_split(root, plan, task, part):
    name = task["name"] + "-" + part + ".json"
    require(Path(name).name == name, "Invalid task ID")
    return read_file(root / "blind" / name, plan["files"][name])


def reference_predictions(x, y, q):
    """Least squares with a tiny diagonal stabilizer for rank deficiency and standardized kNN."""
    columns = list(zip(*x, strict=True))
    means = [stats.mean(c) for c in columns]
    scales = [stats.pstdev(c) or 1 for c in columns]

    def standardize(r):
        return [1.0] + [(v - m) / s for v, m, s in zip(r, means, scales, strict=True)]

    X = [standardize(r) for r in x]
    Q = [standardize(r) for r in q]
    d = len(X[0])
    a = [
        [sum(r[i] * r[j] for r in X) for j in range(d)] + [sum(r[i] * v for r, v in zip(X, y))]
        for i in range(d)
    ]
    for i in range(d):
        k = max(range(i, d), key=lambda k: abs(a[k][i]))
        a[k], a[i] = a[i], a[k]
        if abs(a[i][i]) < 1e-10:
            a[i][i] = 1e-10
        a[i] = [v / a[i][i] for v in a[i]]
        for j in range(d):
            if i != j:
                a[j] = [v - a[j][i] * u for v, u in zip(a[j], a[i])]
    k = math.isqrt(len(x))
    return {
        "training_mean": [stats.mean(y)] * len(q),
        "ols": [sum(v * row[-1] for v, row in zip(r, a)) for r in Q],
        "standardized_knn": [
            stats.mean(y[i] for i in sorted(range(len(x)), key=lambda j: math.dist(r, X[j]))[:k])
            for r in Q
        ],
    }


def freeze(root, entry):
    """Return a receipt to keep separately from the predictions."""
    root = Path(root)
    plan = json.loads((root / "plan.json").read_text())
    record = {"plan": digest(plan), "method": digest(entry), "predictions": {}}
    for task in plan["tasks"]:
        train = read_split(root, plan, task, "train")
        q = read_split(root, plan, task, "queries")
        require(len(q) == task["ntest"] and len(train) == task["ntrain"], "Wrong denominators")
        x, y = map(list, zip(*train))
        require(
            not set(map(tuple, x)).intersection(map(tuple, q)), "Repeated input across partitions"
        )
        preds = reference_predictions(x, y, q)
        for key in ["code", "ablation"]:
            preds[key] = predict(entry[key], x, y, q)
        require(
            all(
                type(v) in (int, float) and math.isfinite(v) for vec in preds.values() for v in vec
            ),
            "Invalid output",
        )
        record["predictions"][task["name"]] = preds
    with (root / "sealed.json").open("x") as f:
        f.write(encode(record))
    return digest(record)


def metrics(truth, prediction):
    require(len(truth) == len(prediction) > 1, "Mismatched observations")
    errors = [a - b for a, b in zip(truth, prediction)]
    m = stats.mean(e * e for e in errors)
    v = stats.pvariance(truth)
    return dict(mae=stats.mean(map(abs, errors)), rmse=math.sqrt(m), r2=1 - m / v if v else None)


def unblind(root, receipt):
    root = Path(root)
    plan = json.loads((root / "plan.json").read_text())
    record = json.loads((root / "sealed.json").read_text())
    require(digest(record) == receipt and digest(plan) == record["plan"], "Broken evaluation seal")
    results = []
    for task in plan["tasks"]:
        y = read_split(root, plan, task, "private")
        scores = {k: metrics(y, v) for k, v in record["predictions"][task["name"]].items()}
        c = scores["code"]
        wins = all(
            c["mae"] < scores[b]["mae"] and c["rmse"] <= scores[b]["rmse"]
            for b in ("ols", "standardized_knn")
        )
        results.append(dict(task=task, metrics=scores, beats_controls=wins))
    return {
        "receipt": receipt,
        "method": record["method"],
        "criterion": plan["criterion"],
        "results": results,
        "wins": sum(r["beats_controls"] for r in results),
        "total": len(results),
    }


def campaign(root, cfg):
    """Generate before access to test inputs. Seal all predictions before scoring any dataset."""
    from . import clients, fusion, paper

    root = Path(root)
    plan = json.loads((root / "plan.json").read_text())
    require(
        plan["metrics"] == ["mae", "rmse", "r2"]
        and plan["baselines"] == ["training_mean", "ols", "standardized_knn"],
        "Unexpected score contract",
    )
    require(
        len(plan["tasks"]) >= 2 and len({t["name"] for t in plan["tasks"]}) == len(plan["tasks"]),
        "Distinct dataset IDs required",
    )
    context = {
        "question": "Design a portable predictive method for continuous outcomes.",
        "dimensions": [[task["ntrain"], task["features"]] for task in plan["tasks"]],
        "baselines": plan["baselines"],
        "criterion": plan["criterion"],
    }
    rule = "Design one hypothesis and method for all datasets. Return {name:string,hypothesis:string,falsifier:string,code:string,ablation:string,removed:string}. Both methods must be complete deterministic ES2020 function expressions (X,y,Q)=>Q.map(row=>prediction) trained only on numeric X and y. Return finite numeric predictions. QuickJS has no IO and a two-second CPU limit. No benchmark-specific rules. No files or tools."
    meter = {}
    trace = {}
    if not (root / "entry.json").exists():
        require(not (root / "sealed.json").exists(), "Cannot replace frozen entry")
        if fusion.enabled(cfg, "ideas"):
            method = fusion.reason(cfg, "ideas", rule, context, meter, trace)
        else:
            method, meter = clients.invoke(cfg["author"], rule, context)
        paper.save(root / "proposals.json", dict(context=context, trace=trace, usage=meter))
        paper.save(root / "entry.json", method)
    method = json.loads((root / "entry.json").read_text())
    receipt_path = root / "receipt.txt"
    if not receipt_path.exists():
        token = freeze(root, method)
        with receipt_path.open("x") as f:
            f.write(token)
    if not (root / "benchmark.json").exists():
        paper.save(root / "benchmark.json", unblind(root, receipt_path.read_text().strip()))
    return paper.publish(root, cfg)


def prepare_suite(manifest, destination):
    """Convert pre-split numeric regression tables into separate training, query and label files."""
    import csv

    spec = json.loads(manifest.read_text())
    tasks = spec["tasks"]
    require(len(tasks) >= 2, "At least two studies are required")
    require(not destination.exists(), "Choose a fresh directory")
    files = {}
    definitions = []
    studies = {}
    for i, t in enumerate(tasks):
        key = f"study-{i + 1}"
        features = t["features"]
        target = t["target"]
        require(
            features and len(features) == len(set(features)) and target not in features,
            "Invalid predictor columns",
        )

        def parse(part):
            with (manifest.parent / t[part]).open(encoding="utf-8-sig", newline="") as f:
                rows = csv.DictReader(f, delimiter=t.get("delimiter", ","))
                require(
                    rows.fieldnames and len(set(rows.fieldnames)) == len(rows.fieldnames),
                    "Ambiguous header",
                )
                return [
                    (
                        [float(r[k]) for k in features],
                        float(r[target]),
                        r[t["group"]] if t.get("group") else None,
                    )
                    for r in rows
                ]

        train, test = parse("train"), parse("test")
        require(len(train) >= 3 and len(test) >= 2, "Insufficient split sizes")
        if t.get("group"):
            require(
                all(row[2].strip() for row in train + test)
                and not {r[2] for r in train}.intersection(r[2] for r in test),
                "Repeated group across partitions",
            )
        require(
            not {tuple(x) for x, _, _ in train}.intersection(tuple(x) for x, _, _ in test),
            "Repeated input across partitions",
        )
        definitions.append(
            dict(
                name=key,
                source=t["doi"],
                split=t["split"],
                ntrain=len(train),
                ntest=len(test),
                features=len(features),
            )
        )
        studies[key] = {field: t[field] for field in ("name", "title", "url", "description")}
        files[key + "-train.json"] = encode([[x, y] for x, y, _ in train]).encode()
        files[key + "-queries.json"] = encode([x for x, _, _ in test]).encode()
        files[key + "-private.json"] = encode([y for _, y, _ in test]).encode()
    plan = dict(
        tasks=definitions,
        metrics=["mae", "rmse", "r2"],
        baselines=["training_mean", "ols", "standardized_knn"],
        criterion="MAE strictly below OLS and kNN with RMSE no higher than either. Keep all tasks.",
        seed=spec.get("seed", 4271),
        files={k: hashlib.sha256(v).hexdigest() for k, v in files.items()},
    )
    destination.mkdir(mode=0o700, parents=True)
    (destination / "blind").mkdir()
    for k, v in files.items():
        (destination / "blind" / k).write_bytes(v)
    (destination / "plan.json").write_text(encode(plan))
    (destination / "studies.json").write_text(encode(studies))
    return {"tasks": len(tasks), "plan": digest(plan)}

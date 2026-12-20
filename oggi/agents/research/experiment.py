"""Bounded, no-I/O JavaScript predictors. Labels and scoring stay in Python."""

import csv
import hashlib
import json
import math
import random
import statistics
from pathlib import Path

from .engine import encode, require

MEAN = "(x,y,q)=>q.map(()=>y.reduce((a,b)=>a+b,0)/y.length)"
MODE = "(x,y,q)=>{const c=new Map();for(const v of y)c.set(v,(c.get(v)||0)+1);return q.map(()=>Array.from(c.keys()).sort((a,b)=>c.get(b)-c.get(a))[0]);}"


def read_table(path):
    path = Path(path)
    require(
        path.is_file()
        and path.suffix.lower() in (".tsv", ".csv")
        and path.stat().st_size <= 8_000_000,
        "Expected a local CSV or TSV under 8 MB",
    )
    raw = path.read_bytes()
    data = csv.reader(
        raw.decode("utf-8-sig").splitlines(),
        delimiter="\t" if path.suffix.lower() == ".tsv" else ",",
    )
    names = next(data, [])
    require(
        2 <= len(names) <= 100
        and len(set(names)) == len(names)
        and all(n.strip() and len(n) < 128 for n in names),
        "Invalid column names",
    )
    rows = list(filter(bool, data))
    require(
        40 <= len(rows) <= 4000
        and all(len(r) == len(names) and all(x.strip() for x in r) for r in rows),
        "Supply 40..4000 complete independent rows",
    )
    columns = {}
    for name, col in zip(names, zip(*rows)):
        try:
            nums = list(map(float, col))
        except ValueError:
            columns[name] = "categorical"
        else:
            require(all(map(math.isfinite, nums)), "Non-finite cell")
            columns[name] = "numeric"
    return {"columns": columns, "count": len(rows), "snapshot": hashlib.sha256(raw).hexdigest()}, [
        dict(zip(names, r)) for r in rows
    ]


def design(answer, meta, seed):
    target = answer["target"]
    features = answer["features"]
    metric = answer["metric"]
    require(
        isinstance(features, list)
        and features
        and len(set(features)) == len(features)
        and all(meta["columns"].get(f) == "numeric" and f != target for f in features),
        "Select distinct numeric features without the endpoint",
    )
    require(
        target in meta["columns"]
        and (metric == "accuracy" or (metric == "mae" and meta["columns"][target] == "numeric")),
        "Unsupported endpoint",
    )
    ids = [str(k) for k in range(meta["count"])]
    random.Random(seed).shuffle(ids)
    n = len(ids) // 10
    return {
        "target": target,
        "features": features,
        "metric": metric,
        "baseline": "constant",
        "min_gain": 0,
        "controls": answer["controls"],
        "direction": "min" if metric == "mae" else "max",
        "snapshot": meta["snapshot"],
        "splits": {
            "pilot": ids[:n],
            "development": ids[n : n * 3],
            "validation": ids[n * 3 : n * 5],
        },
        "train": ids[n * 5 :],
        "seed": seed,
    }


def predict(code, train, labels, query):
    import quickjs

    require(isinstance(code, str) and 0 < len(code) <= 12000, "Invalid predictor size")
    ctx = quickjs.Context()
    ctx.set_memory_limit(67108864)
    ctx.set_time_limit(2)
    ctx.set_max_stack_size(512 * 1024)
    # No Python callable, filesystem, network, clock or expected outcome is passed.
    ctx.eval("globalThis.Date=undefined; Math.random=undefined;")
    value = ctx.eval(
        "const f=("
        + code.strip().rstrip(";")
        + ");JSON.stringify(f(..."
        + encode([train, labels, query])
        + "))"
    )
    result = json.loads(value)
    require(
        type(result) is list and len(result) == len(query),
        "Predictor must emit one value per input row",
    )
    return result


def evaluate(rows, protocol, split, codes, shuffle=False):
    features = protocol["features"]
    units = protocol["splits"][split]

    def matrix(ids):
        return [[float(rows[int(i)][f]) for f in features] for i in ids]

    regression = protocol["metric"] == "mae"

    def label(i):
        v = rows[int(i)][protocol["target"]]
        return float(v) if regression else v

    x = matrix(protocol["train"])
    y = [label(i) for i in protocol["train"]]
    if shuffle:
        random.Random(protocol["seed"] + 1).shuffle(y)
    q = matrix(units)
    scores = {}
    predictions = {}
    secondary = {}
    for name, code in codes.items():
        result = predict(code, x, y, q)
        if regression:
            require(
                all(type(v) in (int, float) and math.isfinite(v) for v in result),
                "Invalid numeric predictions",
            )
            scores[name] = {i: abs(v - label(i)) for v, i in zip(result, units)}
        else:
            require(all(type(v) is str and v in y for v in result), "Unknown predicted class")
            scores[name] = {i: int(v == label(i)) for v, i in zip(result, units)}
        if regression:
            secondary[name] = {
                "rmse": math.sqrt(statistics.mean(x * x for x in scores[name].values())),
                "median_absolute_error": statistics.median(scores[name].values()),
            }
        else:
            levels = set(label(i) for i in units)
            secondary[name] = {
                "balanced_accuracy": statistics.mean(
                    statistics.mean(scores[name][i] for i in units if label(i) == k) for k in levels
                )
            }
        predictions[name] = hashlib.sha256(encode(result).encode()).hexdigest()
    return {
        "scores": scores,
        "secondary": secondary,
        "provenance": {
            "split": split,
            "input": protocol["snapshot"],
            "prediction_digest": predictions,
            "runtime": "quickjs",
        },
    }


def summary(scores, reference, winner, metric):
    delta = [
        (scores[winner][i] - x) * (1 if metric == "accuracy" else -1)
        for i, x in scores[reference].items()
    ]
    rng = random.Random(95271)
    means = sorted(statistics.mean(rng.choices(delta, k=len(delta))) for _ in range(1000))
    return {
        "metric": metric,
        "baseline_mean": statistics.mean(scores[reference].values()),
        "winner_mean": statistics.mean(scores[winner].values()),
        "n": len(delta),
        "mean_gain": statistics.mean(delta),
        "paired_bootstrap_95": [means[24], means[974]],
        "resamples": 1000,
        "seed": 95271,
    }


def controls(rows, p, split):
    """Fixed diagnostics. Never used to select candidates or set parameters."""
    features = p["features"]

    def x(i):
        return [float(rows[int(i)][f]) for f in features]

    def y(i):
        return float(rows[int(i)][p["target"]])

    groups = {i: label for label, ids in dict(train=p["train"], **p["splits"]).items() for i in ids}
    seen = {}
    for i, label in groups.items():
        key = tuple(x(i)) + (rows[int(i)][p["target"]],)
        seen.setdefault(key, set()).add(label)
    info = {
        "identical_records_across_splits": sum(len(v) > 1 for v in seen.values()),
        "repeated_rows": len(rows) - len(seen),
    }
    if p["metric"] != "mae":
        return info
    train = p["train"]
    test = p["splits"][split]
    X = list(map(x, train))
    Y = list(map(y, train))
    Q = list(map(x, test))
    T = list(map(y, test))

    def mae(pred):
        return statistics.mean(abs(v - t) for v, t in zip(pred, T, strict=True))

    def linear(cols):
        z = [[1] + [r[j] for j in cols] for r in X]
        d = len(z[0])
        a = [
            [sum(row[i] * row[j] for row in z) for j in range(d)]
            + [sum(row[i] * v for row, v in zip(z, Y))]
            for i in range(d)
        ]
        for i in range(d):
            idx = max(range(i, d), key=lambda k: abs(a[k][i]))
            a[i], a[idx] = a[idx], a[i]
            if abs(a[i][i]) < 1e-10:
                return None
            a[i] = [v / a[i][i] for v in a[i]]
            for j in range(d):
                if j != i:
                    a[j] = [left - a[j][i] * right for left, right in zip(a[j], a[i])]
        return mae(a[0][-1] + sum(a[t + 1][-1] * r[j] for t, j in enumerate(cols)) for r in Q)

    info["training_median_mae"] = mae([statistics.median(Y)] * len(test))
    if len(features) <= 16 and len(rows) <= 1000:
        info["single_feature_ols_mae"] = {f: linear([j]) for j, f in enumerate(features)}
        info["all_feature_ols_mae"] = linear(range(len(features)))
        k = max(1, int(math.sqrt(len(X))))
        info["knn_k"] = k
        info["raw_euclidean_knn_mae"] = mae(
            statistics.mean(
                Y[j] for j in sorted(range(len(X)), key=lambda j: math.dist(X[j], r))[:k]
            )
            for r in Q
        )
    return info


def replay(snapshot, path):
    """Replay all development arms against the original frozen data, never validation."""
    meta, rows = read_table(path)
    require(snapshot["inputs"]["snapshot"] == meta["snapshot"], "Dataset snapshot mismatch")
    from .integrity import verify

    audit = verify(snapshot)
    source = snapshot["artifacts"]
    verified = []
    for record in snapshot["run"]["history"]:
        stage = record["stage"]
        obj = source[record["id"]]
        if stage == "protocol":
            protocol = obj
            require(design(protocol, meta, protocol["seed"]) == protocol, "Protocol split mismatch")
        if stage == "ideas":
            methods = {x["id"]: x for x in obj["candidates"]}
        if stage in ("pilot", "experiment", "ablation"):
            split = "pilot" if stage == "pilot" else "development"
            if stage == "ablation":
                winner = obj["_evaluation"]["reference"]
                codes = {
                    winner: methods[winner]["code"],
                    "removed_" + winner: methods[winner]["ablation"],
                }
            else:
                baseline = MEAN if protocol["metric"] == "mae" else MODE
                codes = {
                    k: baseline if k == "constant" else methods[k]["code"] for k in obj["scores"]
                }
            result = evaluate(rows, protocol, split, codes)
            require(
                result["scores"] == obj["scores"]
                and result["provenance"] == obj["provenance"]
                and ("secondary" not in obj or result["secondary"] == obj["secondary"]),
                "Replay mismatch: " + record["id"],
            )
            verified.append(record["id"])
    require(verified, "No measurements to replay")
    return {
        "run_id": snapshot["run"]["run_id"],
        "verified": verified,
        "validation_reopened": False,
        "integrity": audit,
    }

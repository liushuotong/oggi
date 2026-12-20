"""Evidence-bound manuscript assembly and independent, bounded review for blind suites."""

import json
import math
import random
from pathlib import Path

from . import benchmark, clients, experiment
from .engine import require
from .integrity import digest

SECTIONS = (
    "title",
    "abstract",
    "introduction",
    "methods",
    "results",
    "discussion",
    "limitations",
    "conclusion",
)


def save(path, value):
    with path.open("x", encoding="utf8") as f:
        json.dump(value, f, indent=2, ensure_ascii=False)


def extra(root, plan, entry, kind):
    """Review-requested robustness checks on training partitions only."""
    require(
        kind in {"permutation", "half_training", "reverse_order", "feature_drop"},
        "Control not allowed",
    )
    out = {}
    for task in plan["tasks"]:
        rows = benchmark.read_split(root, plan, task, "train")
        n = len(rows) * 4 // 5
        training = rows[:n]
        test = rows[n:]
        X, Y = map(list, zip(*training))
        Q, T = map(list, zip(*test))
        if kind == "permutation":
            random.Random(plan["seed"]).shuffle(Y)
        elif kind == "half_training":
            X, Y = X[: n // 2], Y[: n // 2]
        elif kind == "reverse_order":
            X, Y = X[::-1], Y[::-1]
        else:
            require(len(X[0]) >= 2, "Feature removal requires at least two features")
            X = [r[:-1] for r in X]
            Q = [r[:-1] for r in Q]
        out[task["name"]] = benchmark.metrics(T, experiment.predict(entry["code"], X, Y, Q))
    return dict(
        control=kind, partition="training only, last fifth used as pseudo-test", results=out
    )


def prepare(root):
    root = Path(root)

    def read(name):
        return json.loads((root / name).read_text())

    plan = read("plan.json")
    method = read("entry.json")
    record = read("benchmark.json")
    require(
        digest(method) == record["method"] and record == benchmark.unblind(root, record["receipt"]),
        "Frozen inputs or results changed",
    )
    return {
        "plan": {k: v for k, v in plan.items() if k != "files"},
        "method": method,
        "measurements": record,
        "studies": read("studies.json"),
    }


def publish(root, cfg, rounds=2):
    """Persist each model result before moving on. Never silently overwrite an earlier review."""
    require(1 <= rounds <= 4, "Invalid review budget")
    root = Path(root)
    context = prepare(root)
    out = root / "paper"
    out.mkdir(exist_ok=True)

    def call(step, role, request, inputs):
        file = out / (step + ".json")
        receipt = digest([cfg[role]["model"], request, inputs])
        if file.exists():
            prior = json.loads(file.read_text())
            require(prior["receipt"] == receipt, "Stale decision. Use a new output directory.")
            return prior["answer"]
        answer, usage = clients.invoke(cfg[role], request, inputs)
        require(answer, "Empty response from writing or review client")
        save(file, dict(receipt=receipt, answer=answer, usage=usage))
        return answer

    reviews = []
    supplements = []
    for iteration in range(rounds + 1):
        draft = call(
            f"draft-{iteration}",
            "author",
            "Prepare an evidence-limited English methods manuscript. Return a JSON object with string fields title, abstract, introduction, methods, results, discussion, limitations, conclusion. Use substantial complete prose. The editor inserts all numerical tables automatically. Use no digits, numeric claims, citations or invented data in prose. Refer to datasets by study names and to the appendix by name. Discuss the strongest controls and negative findings. No cross-paper performance claim. Anonymized inputs and held-out outcomes were hidden during design, not proof that a model has never seen published data. Distinguish this transfer test from complete reproduction of the papers. Answer the last review explicitly in the revised text.",
            dict(context, previous_reviews=reviews, supplements=supplements),
        )
        require(
            all(isinstance(draft.get(k), str) and draft[k].strip() for k in SECTIONS),
            "Incomplete paper",
        )
        decision = call(
            f"review-{iteration}",
            "reviewer",
            "Audit the entire manuscript against the supplied method, metrics, provenance and limits. Return {decision:'accept'|'revise'|'supplement'|'stop',issues:[strings],rationale:string,control:'permutation'|'half_training'|'reverse_order'|'feature_drop'|null}. Request one informative training-only diagnostic if necessary, never tune on the held-out data. The publisher inserts accurate numerical tables and references. Do not repeat a completed diagnostic.",
            dict(context, draft=draft, supplements=supplements),
        )
        require(
            decision.get("decision") in ("accept", "revise", "supplement", "stop"), "Invalid review"
        )
        reviews.append(decision)
        if decision["decision"] in ("accept", "stop") or iteration == rounds:
            break
        if decision["decision"] == "supplement":
            k = decision["control"]
            require(not any(x["control"] == k for x in supplements), "Repeated supplement")
            path = out / f"control-{iteration}.json"
            if not path.exists():
                save(path, extra(root, context["plan"], context["method"], k))
            supplements.append(json.loads(path.read_text()))
    result = dict(draft=draft, reviews=reviews, supplements=supplements, receipt=digest(context))
    if not (out / "manuscript.json").exists():
        save(out / "manuscript.json", result)
    require(
        json.loads((out / "manuscript.json").read_text()) == result,
        "Manuscript differs from reviewed text",
    )
    render(root)
    return {
        "status": reviews[-1]["decision"],
        "review_count": len(reviews),
        "supplements": len(supplements),
    }


def render(root):
    root = Path(root)
    context = prepare(root)
    out = root / "paper"
    paper = json.loads((out / "manuscript.json").read_text())
    require(paper["receipt"] == digest(context), "Paper source changed")
    revision = len(paper["reviews"]) - 1
    require(
        revision >= 0
        and paper["draft"] == json.loads((out / f"draft-{revision}.json").read_text())["answer"],
        "Manuscript differs from reviewed text",
    )
    require(
        all(
            review == json.loads((out / f"review-{i}.json").read_text())["answer"]
            for i, review in enumerate(paper["reviews"])
        ),
        "Review history mismatch",
    )
    draft = paper["draft"]
    results = context["measurements"]
    studies = context["studies"]
    lines = [
        "# " + draft["title"],
        "",
        f"Internal manuscript · model review: {paper['reviews'][-1]['decision']}",
        "",
    ]
    for section in SECTIONS[1:]:
        lines += ["## " + section.title(), "", draft[section], ""]
        if section == "methods":
            lines += ["| Study | Train | Held out | Split |", "|---|---:|---:|---|"]
            for t in context["plan"]["tasks"]:
                lines.append(
                    f"| {studies[t['name']]['name']} | {t['ntrain']} | {t['ntest']} | {t['split']} |"
                )
            lines += ["", "Prespecified criterion: " + results["criterion"], ""]
        if section == "results":
            lines += [
                f"Studies passing the joint criterion: {results['wins']}/{results['total']}.",
                "",
                "| Study | Method | MAE | RMSE | R² |",
                "|---|---|---:|---:|---:|",
            ]
            for row in results["results"]:
                for key, v in row["metrics"].items():
                    vals = [
                        "undefined" if v[k] is None else format(v[k], ".5g")
                        for k in ("mae", "rmse", "r2")
                    ]
                    lines.append(
                        f"| {studies[row['task']['name']]['name']} | {key} | "
                        + " | ".join(vals)
                        + " |"
                    )
            lines += [
                "",
                "![Paired accuracy ratios](comparison.svg)",
                "",
                "**Figure 1.** Candidate error divided by each reference error. Ratios below one favor the candidate. Panels show MAE and RMSE. These are point estimates on separate held-out sets.",
                "",
            ]
    lines += ["## References and data", ""]
    for task in context["plan"]["tasks"]:
        spec = studies[task["name"]]
        lines.append(
            f"- {spec['name']}. [{spec['title']}](https://doi.org/{task['source']}). [Data]({spec['url']}). {spec['description']}"
        )
    lines += [
        "",
        "## Supplementary material",
        "",
        "Review decisions and training-only checks",
        "",
        "~~~json",
        json.dumps({k: paper[k] for k in ("reviews", "supplements")}, indent=2),
        "~~~",
        "",
        "## Reproducibility",
        "",
        "Prediction receipt: " + results["receipt"],
        "",
        "The frozen source is in [entry.json](../entry.json). The split manifest is in [plan.json](../plan.json). Candidate and ablation share each split. kNN uses training standardization and floor(sqrt(training size)) neighbors. OLS includes an intercept and stabilizes near-zero pivots.",
        "",
    ]
    (out / "paper.md").write_text("\n".join(lines))
    plot(results, studies, out)


def plot(results, studies, out):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    font = (
        "Arial"
        if any(f.name == "Arial" for f in font_manager.fontManager.ttflist)
        else "DejaVu Sans"
    )
    plt.rcParams.update(
        {
            "font.family": font,
            "font.size": 6,
            "pdf.fonttype": 42,
            "svg.fonttype": "none",
            "axes.spines.top": False,
            "axes.spines.right": False,
        }
    )
    fig, axes = plt.subplots(1, 2, figsize=(166 / 25.4, 59 / 25.4), sharey=True)
    rows = results["results"]
    for ax, key in zip(axes, ("mae", "rmse")):
        ax.axvline(1, color="#666666", lw=0.55, ls="--")
        for j, (reference, color) in enumerate(
            (("ols", "#4393C3"), ("standardized_knn", "#D6604D"))
        ):
            values = [
                x["metrics"]["code"][key] / x["metrics"][reference][key]
                if x["metrics"][reference][key]
                else math.nan
                for x in rows
            ]
            ax.scatter(
                values,
                [i + (j - 0.5) * 0.16 for i in range(len(rows))],
                color=color,
                edgecolors="none",
                s=18,
                label=["OLS", "kNN"][j],
            )
        ax.set_xlabel(key.upper() + " ratio")
        ax.set_yticks(range(len(rows)), [studies[x["task"]["name"]]["name"] for x in rows])
    axes[0].invert_yaxis()
    fig.legend(
        *axes[0].get_legend_handles_labels(),
        loc="upper center",
        ncol=2,
        frameon=False,
        title="Reference",
    )
    fig.subplots_adjust(left=0.17, right=0.98, top=0.77, bottom=0.2, wspace=0.19)
    for fmt in ("pdf", "svg", "png"):
        fig.savefig(out / ("comparison." + fmt), dpi=160)
    plt.close(fig)

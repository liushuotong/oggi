"""Render an evidence report directly from a consistent journal snapshot."""

import json


def markdown(snapshot):
    run = snapshot["run"]
    history = run["history"]
    artifacts = snapshot["artifacts"]
    latest = {h["stage"]: artifacts[h["id"]] for h in history if h["action"] != "stop"}
    out = [
        "# " + run["question"],
        "",
        f"Run `{run['run_id']}` · {run['workflow']} · {run['state']} · version {run['version']}",
        "",
    ]
    if run["state"] != "completed":
        out += [
            "**Incomplete record. Review pending, failed or stopped attempts before interpreting these results.**",
            "",
        ]
    validation = latest.get("validate", {})
    if "statistics" in validation and "prediction_digest" in validation.get("provenance", {}):
        stats = validation["statistics"]
        out += [
            "## Held-out comparison",
            "",
            f"Endpoint: {stats['metric']} on {stats['n']} held-out rows. Positive gain favors the selected predictor against the constant baseline only.",
            "",
            "| Predictor | Score |",
            "|---|---:|",
            f"| {run['winner']} | {stats['winner_mean']:.6g} |",
            f"| Constant | {stats['baseline_mean']:.6g} |",
        ]
        controls = validation.get("controls", {})
        for k, v in controls.items():
            if k.endswith("_mae") and isinstance(v, (int, float)):
                out.append(f"| {k} | {v:.6g} |")
            if k == "single_feature_ols_mae":
                for col, score in v.items():
                    if score is not None:
                        out.append(f"| OLS ({col}) | {score:.6g} |")
        a, b = stats["paired_bootstrap_95"]
        out += [
            "",
            f"Mean paired gain: {stats['mean_gain']:.6g}. Bootstrap interval (95%): [{a:.6g}, {b:.6g}]. This interval assumes independent rows.",
            "",
        ]
        if stats["metric"] == "mae" and any(
            isinstance(v, (int, float)) and k.endswith("_mae") and v < stats["winner_mean"]
            for k, v in controls.items()
        ):
            out += [
                "**A diagnostic control had lower held-out error than the selected method.** The winner was selected on development data. No selection was repeated on the held-out rows.",
                "",
            ]
    if run.get("finding"):
        out += [
            "Primary comparison against the registered baseline — "
            + run["finding"]
            + ". This is a descriptive decision under the registered rule.",
            "",
        ]
    if "draft" in latest:
        out += [
            "## Draft",
            "",
            str(latest["draft"]["report"]),
            "",
            "### Limitations",
            "",
            str(latest["draft"]["limitations"]),
            "",
        ]
    if "protocol" in latest and run["workflow"] == "discovery-v1":
        p = latest["protocol"]
        out += [
            "## Registered comparison",
            "",
            f"{p['metric']} · {p['direction']} · minimum gain {p['min_gain']} · baseline {p['baseline']}",
            "",
            (
                "Planning notes (the actual controls and single split are documented above): "
                if "snapshot" in p
                else ""
            )
            + str(p["controls"]),
            "",
            "Positive gain favors the candidate over the row reference. SD is the sample standard deviation of paired differences.",
            "",
            "| Stage | Reference | Candidate | Units | Wins | Mean gain | SD |",
            "|---|---|---|---:|---:|---:|---:|",
        ]
        for h in history:
            evaluation = artifacts[h["id"]].get("_evaluation")
            if evaluation:
                for item in evaluation["ranking"]:
                    out.append(
                        f"| {h['stage']} | {evaluation['reference']} | {item['id']} | {item['n']} | {item['wins']} | {item['gain']:.6g} | {item['sd']:.6g} |"
                    )
        out += [""]
    for name in (
        "scope",
        "ideas",
        "critique",
        "freeze",
        "supplement",
        "review",
        "meta_review",
        "audit",
    ):
        if name in latest:
            payload = {
                k: v for k, v in latest[name].items() if k not in ("replay_scores", "_fusion")
            }
            out += [
                "## " + name.replace("_", " ").title(),
                "",
                "~~~json",
                json.dumps(payload, indent=2, ensure_ascii=False),
                "~~~",
                "",
            ]
    decisions = [
        (h, artifacts[h["id"]]["_fusion"]) for h in history if "_fusion" in artifacts[h["id"]]
    ]
    if decisions:
        out += ["## Evidence reconciliation", ""]
        for h, d in decisions:
            out += [
                f"### {h['stage']} · {h['id']}",
                "",
                "~~~json",
                json.dumps(
                    {"assessment": d.get("assessment", {}), "skipped": d.get("skipped", {})},
                    indent=2,
                    ensure_ascii=False,
                ),
                "~~~",
                "",
            ]
    usage = snapshot["usage"]
    out += [
        "## Usage",
        "",
        f"Reported USD {usage['reported_usd']:.6f} · estimated USD {usage['estimated_usd']:.6f} · {usage['unknown_cost_attempts']} attempts without a cost.",
        "",
        "## Evidence index",
        "",
    ]
    for h in history:
        out.append(f"- {h['stage']} · {h['agent']} · {h['action']} · `{h['id']}`")
    return "\n".join(out) + "\n"

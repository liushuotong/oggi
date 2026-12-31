"""Independent structural checks. Digest receipts are anchored in the original local journal."""

import hashlib
import json
import re

from .ledger import check


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def split_check(p):
    groups = dict(p["splits"])
    if "train" in p:
        groups["train"] = p["train"]
    used = set()
    for ids in groups.values():
        check(
            isinstance(ids, list) and ids and all(isinstance(i, str) and i.strip() for i in ids),
            "Invalid unit list",
        )
        check(
            len(set(ids)) == len(ids) and used.isdisjoint(ids),
            "Overlapping training or evaluation IDs",
        )
        used.update(ids)
    if "groups" in p:
        owners = {}
        check(set(p["groups"]) == used, "Missing group assignments")
        for owner, ids in groups.items():
            for i in ids:
                group = p["groups"][i]
                check(
                    isinstance(group, str)
                    and group.strip()
                    and owners.setdefault(group, owner) == owner,
                    "Group crosses splits",
                )


def validation(p, winner, v):
    from .discovery import mapping
    from .experiment import summary

    ids = p["splits"]["validation"]
    base = p["baseline"]
    mapping(v["scores"], ids, [base, winner])
    if "snapshot" in p or "statistics" in v:
        check(p["metric"] in ("mae", "accuracy"), "Unsupported built-in statistic")
        check(
            p["direction"] == ("min" if p["metric"] == "mae" else "max"),
            "Metric direction mismatch",
        )
        scores = {k: {i: values[i] for i in ids} for k, values in v["scores"].items()}
        check(
            all(
                (n >= 0 if p["metric"] == "mae" else n in (0, 1))
                for values in scores.values()
                for n in values.values()
            ),
            "Out of range score",
        )
        computed = summary(scores, base, winner, p["metric"])
        check(computed == v.get("statistics"), "Validation summary disagrees with observations")
        if "snapshot" in p:
            check(
                v["provenance"].get("input") == p["snapshot"]
                and v["provenance"].get("split") == "validation",
                "Validation input mismatch",
            )
    return True


def check_text(draft, v, *, get=None, keys=()):
    stats = v.get("statistics")
    if not stats:
        return
    claim = draft["report"]
    check(isinstance(claim, str) and claim.strip(), "Missing manuscript")
    if (stats["metric"] == "mae" and stats["winner_mean"] > 0) or (
        stats["metric"] == "accuracy" and stats["winner_mean"] < 1
    ):
        check(
            not re.search(
                r"\b(?:perfect (?:prediction|accuracy)|zero (?:error|mae)|no errors?|100% accuracy)\b|零误差|完全正确",
                claim,
                re.I,
            ),
            "Unsupported perfect-performance claim",
        )
    fields = {"report": claim, "limitations": draft.get("limitations","")}
    check(isinstance(fields["limitations"],str), "Invalid limitations")
    if str(draft.get("metric_bindings", "")):
        check(
            draft["metric_bindings"]
            == digest({**fields, "statistics": stats}),
            "Draft measurement binding mismatch",
        )
    if "_metric_template" not in draft and not any(re.search(r"\d",v) for v in fields.values()):
        return  # Earlier qualitative-only reports.
    from . import auto, fusion
    context = auto.draft_metrics(get,keys) if get is not None else {"validation":stats}
    if "_metric_template" in draft:
        template=draft["_metric_template"]
        check(isinstance(template,dict) and template.keys()==fields.keys(),"Invalid measurement template")
        rendered=dict(template)
        fusion.render_draft(rendered,context)
        check(all(rendered[k]==v for k,v in fields.items()),"Draft numbers disagree with recorded metrics")
    else:
        # Pre-template fusion records saved the referenced keys. Only allow
        # their recorded representations, never an arbitrary self-signed number.
        metric_keys=draft.get("_fusion",{}).get("assessment",{}).get("metric_keys",[])
        table=fusion.metrics(context)
        check(draft.get("metric_bindings") and isinstance(metric_keys,list) and metric_keys
              and all(isinstance(k,str) and k in table for k in metric_keys),
              "Draft numbers must reference recorded metrics")
        actual={n for text in fields.values() for n in re.findall(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?",text)}
        check(actual=={format(table[k],".6g") for k in metric_keys},"Draft numbers disagree with recorded metrics")


def verify(snapshot):
    """Rebuild comparisons from public measurements. No holdout execution."""
    from .discovery import ranked

    run = snapshot["run"]
    history = run["history"]
    latest = {}
    checks = []
    seen = set()
    winner = None
    for h in history:
        ident = h["id"]
        obj = snapshot["artifacts"][ident]
        check(ident not in seen, "Duplicate receipt")
        seen.add(ident)
        if "digest" in h or snapshot.get("schema") == "oggi.agents.research/3":
            check(h.get("digest") == digest(obj), "Replay mismatch: artifact " + ident)
        if h["action"] == "stop":
            continue
        stage = h["stage"]
        latest[stage] = ident
        if run["workflow"] != "discovery-v1":
            continue
        if stage == "protocol":
            p = obj
            split_check(p)
        elif stage in ("pilot", "experiment", "ablation", "validate"):
            split = {"pilot": "pilot", "validate": "validation"}.get(stage, "development")
            base = winner if stage == "ablation" else p["baseline"]
            ranking = ranked(p, obj["scores"], split, list(obj["scores"]), base)
            check(
                obj["_evaluation"] == dict(split=split, reference=base, ranking=ranking),
                "Ranking mismatch",
            )
            if stage == "experiment" and ranking[0]["meets_threshold"]:
                winner = ranking[0]["id"]
            if stage == "validate":
                check(not checks, "Multiple holdout accesses")
                validation(p, winner, obj)
                checks.append(ident)
        elif stage == "draft":
            check_text(obj, snapshot["artifacts"][latest["validate"]],
                       get=lambda name:snapshot["artifacts"][latest[name]], keys=latest)
        elif stage == "audit":
            check(
                obj["replay_scores"] == snapshot["artifacts"][latest["experiment"]]["scores"],
                "Development replay mismatch",
            )
            check(
                all(obj[k] is True for k in ("protocol_check", "source_check", "method_check")),
                "Missing audit checks",
            )
    check(seen == set(snapshot["artifacts"]), "Unindexed artifact")
    if run["workflow"] == "discovery-v1" and run["state"] == "completed":
        check(
            len(checks) == 1 and latest.get("audit") and winner == run["winner"],
            "Incomplete evidence",
        )
        check(all(latest.get(k) == i for k, i in run["frozen"].items()), "Frozen stage changed")
    return {
        "artifacts_checked": len(seen),
        "validation_checked": bool(checks),
        "journal_digests": bool(history) and all("digest" in h for h in history),
    }

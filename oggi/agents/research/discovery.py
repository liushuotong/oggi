"""Prospective paired comparisons. Decisions are computed from raw observations."""

from math import isfinite
from statistics import mean, stdev

from . import integrity
from .ledger import check, number
from .workflow import Stage, Workflow

discovery_workflow = Workflow(
    "discovery-v1",
    (
        Stage(
            "scope",
            "Identify closest sources, limitations and competing explanations.",
            ("sources", "gap", "alternatives"),
        ),
        Stage(
            "protocol",
            "Predeclare scalar metric, direction (min or max), minimum meaningful gain, baseline ID, controls and independent sampling units. Provide disjoint lists of opaque IDs under splits: pilot, development and validation.",
            ("metric", "direction", "min_gain", "baseline", "controls", "splits"),
        ),
        Stage(
            "ideas",
            "Propose at least two distinct mechanisms. Each candidate needs id, hypothesis and falsifier. In a revision include the incumbent plus a new idea informed by prior failures.",
            ("candidates", "rationale"),
        ),
        Stage(
            "pilot",
            "Run baseline and all ideas on pilot units. Return scores as arm -> unit -> scalar, and reproducible provenance. Absolute scale must match protocol.",
            ("scores", "provenance"),
            checkpoint=True,
        ),
        Stage(
            "experiment",
            "Run baseline and pilot survivors on development units. Return scores and provenance.",
            ("scores", "provenance"),
        ),
        Stage(
            "critique",
            "Inspect negative results and failure modes. Revise for new mechanisms, or advance with the independently ranked candidate.",
            ("assessment", "risks"),
            revise_to="ideas",
            independent_from="experiment",
        ),
        Stage(
            "ablation",
            "Run the winner and at least one named variant without a component on the development units. Return scores and component descriptions.",
            ("scores", "components", "provenance"),
        ),
        Stage(
            "freeze",
            "Check confounding, controls and ablations. Accept the selected method ID under winner, or revise before validation.",
            ("winner", "rationale", "limitations"),
            revise_to="ideas",
            independent_from="ablation",
        ),
        Stage(
            "validate",
            "Execute baseline and frozen winner once on reserved units. Include scores, limitations and provenance.",
            ("scores", "limitations", "provenance"),
            checkpoint=True,
            independent_from="experiment",
        ),
        Stage(
            "draft",
            "Report outcome, uncertainty, failures and limitations. Cite the latest protocol, experiment, ablation, freeze, validation and any supplement by artifact ID in evidence_ids.",
            ("report", "evidence_ids", "limitations"),
        ),
        Stage(
            "review",
            "Review primary evidence. Use revise for text corrections. To require a new development-only control, advance with supplement set to a concrete question. Otherwise set supplement to null.",
            ("assessment", "risks"),
            revise_to="draft",
            independent_from="draft",
        ),
        Stage(
            "supplement",
            "Answer the reviewer with a development-only control. Never reuse validation for optimization.",
            ("question", "observations", "provenance"),
            independent_from="review",
        ),
        Stage(
            "meta_review",
            "Give a reasoned assessment. Revise only the draft, or stop for a new study.",
            ("assessment", "unresolved"),
            revise_to="draft",
            independent_from="draft",
        ),
        Stage(
            "audit",
            "Recompute development scores using clean inputs. Verify the protocol, sources and method implementation. Supply replay_scores, protocol_check, source_check, method_check and notes.",
            ("replay_scores", "protocol_check", "source_check", "method_check", "notes"),
            independent_from="experiment",
        ),
    ),
)


def text(x):
    return isinstance(x, str) and bool(x.strip()) and len(x) <= 2000


def identifiers(xs):
    return (
        isinstance(xs, list)
        and 2 <= len(xs) <= 1000
        and all(text(x) for x in xs)
        and len(set(xs)) == len(xs)
    )


def mapping(data, units, arms):
    check(isinstance(data, dict) and set(data) == set(arms), "Expected exactly the registered arms")
    for values in data.values():
        check(
            isinstance(values, dict) and set(values) == set(units),
            "Paired units missing or unexpected",
        )
        check(
            all(type(x) in (int, float) and isfinite(x) for x in values.values()),
            "Invalid observation",
        )


def ranked(protocol, data, split, arms, base):
    units = protocol["splits"][split]
    mapping(data, units, arms)
    rows = []
    sign = 1 if protocol["direction"] == "max" else -1
    for name in arms:
        if name == base:
            continue
        gains = [sign * (data[name][u] - data[base][u]) for u in units]
        avg = mean(gains)
        rows.append(
            dict(
                id=name,
                n=len(units),
                gain=avg,
                sd=stdev(gains),
                wins=sum(v > 0 for v in gains),
                meets_threshold=avg > 0 and avg >= protocol["min_gain"],
            )
        )
    return sorted(rows, key=lambda row: (-row["gain"], row["id"]))


def apply(db, r, name, value, action):
    """Return an optional next stage, or a terminal state prefixed with a period."""
    import json

    refs = {h["stage"]: h["id"] for h in r["history"]}

    def latest(stage):
        return json.loads(
            db.execute(
                "SELECT body FROM artifacts WHERE run=? AND id=?", (r["run_id"], refs[stage])
            ).fetchone()[0]
        )

    def retry(target):
        if r["revisions"] >= r["max_revisions"]:
            return ".exhausted"
        r["revisions"] += 1
        return target

    check("_evaluation" not in value, "Reserved evaluation field")
    if name == "scope":
        check(
            isinstance(value["sources"], list) and all(text(x) for x in value["sources"]),
            "Provide source references",
        )
        return
    if name == "protocol":
        splits = value["splits"]
        check(
            value["direction"] in ("min", "max")
            and number(value["min_gain"])
            and text(value["baseline"]),
            "Invalid metric direction, gain or baseline",
        )
        check(
            isinstance(splits, dict)
            and set(splits) == {"pilot", "development", "validation"}
            and all(identifiers(x) for x in splits.values()),
            "Provide three sets of independent unit IDs",
        )
        integrity.split_check(value)
        units = sum(splits.values(), [])
        check(len(units) == len(set(units)), "Overlapping split IDs")
        return
    protocol = latest("protocol")
    base = protocol["baseline"]
    if name == "ideas":
        items = value["candidates"]
        check(
            isinstance(items, list)
            and 2 <= len(items) <= 16
            and all(
                isinstance(x, dict)
                and all(text(x.get(k)) for k in ("id", "hypothesis", "falsifier"))
                for x in items
            ),
            "Supply 2..16 testable candidates",
        )
        if "engineering_error" in value:
            check(text(value["engineering_error"]), "Missing implementation diagnostic")
            return retry("ideas")
        arms = [x["id"] for x in items]
        check(identifiers(arms) and base not in arms, "Duplicate or reserved ID")
        seen = r.setdefault("ideas", {})
        check(any(x not in seen for x in arms), "Revision must add a new idea")
        check(
            not r.get("winner") or r["winner"] in arms, "Keep the incumbent for a fair comparison"
        )
        for item in items:
            check(
                seen.get(item["id"], item) == item, "Candidate ID reused for a different definition"
            )
            seen[item["id"]] = item
        r["arms"] = arms
    elif name in ("pilot", "experiment", "validate", "ablation"):
        ablate = name == "ablation"
        arms = r["arms"]
        if ablate:
            arms = value["components"]
            check(
                isinstance(arms, dict)
                and 1 <= len(arms) <= 16
                and all(text(k) and text(v) for k, v in arms.items())
                and not (set(arms) & (set(r["ideas"]) | {base})),
                "Specify new variant IDs and omitted components",
            )
        if name == "validate":
            arms = [r["winner"]]
        reference = r["winner"] if ablate else base
        split = {"pilot": "pilot", "validate": "validation"}.get(name, "development")
        ranking = ranked(protocol, value["scores"], split, [reference, *arms], reference)
        value["_evaluation"] = {"reference": reference, "split": split, "ranking": ranking}
        if name == "pilot":
            r["arms"] = [x["id"] for x in ranking if x["meets_threshold"]]
            if not r["arms"]:
                r["finding"] = "no pilot survivor"
                return retry("ideas")
        elif name == "experiment":
            if not ranking[0]["meets_threshold"]:
                r["finding"] = "no development gain"
                return retry("ideas")
            r["winner"] = ranking[0]["id"]
            r.pop("finding", None)
        elif name == "ablation":
            check(
                value["scores"][reference] == latest("experiment")["scores"][reference],
                "Selected arm changed during ablation",
            )
        else:
            integrity.validation(protocol, r["winner"], value)
            r["finding"] = "supported" if ranking[0]["meets_threshold"] else "not replicated"
    elif name == "freeze":
        check(value["winner"] == r["winner"], "Winner must match scoring")
        if action == "advance":
            r["frozen"] = {
                k: refs[k] for k in ("protocol", "ideas", "pilot", "experiment", "ablation")
            }
    elif name == "draft":
        integrity.check_text(value, latest("validate"), get=latest, keys=refs)
        keys = ["protocol", "experiment", "ablation", "freeze", "validate"]
        if "supplement" in refs:
            keys.append("supplement")
        check(
            {refs[x] for x in keys} <= set(value["evidence_ids"]),
            "Missing primary evidence in draft",
        )
    elif name == "review" and action == "advance":
        if value.get("supplement") is None:
            return "meta_review"
        check(text(value["supplement"]), "Specify a single development control")
    elif name == "supplement":
        check(value["question"] == latest("review")["supplement"], "Wrong supplementary question")
        return retry("draft")
    elif name == "audit":
        check(
            all(value[k] is True for k in ("protocol_check", "source_check", "method_check")),
            "Audit check failed",
        )
        check(value["replay_scores"] == latest("experiment")["scores"], "Reproduction mismatch")
        mapping(
            value["replay_scores"],
            protocol["splits"]["development"],
            latest("experiment")["scores"],
        )
        check(all(refs[k] == v for k, v in r["frozen"].items()), "Frozen result replaced")

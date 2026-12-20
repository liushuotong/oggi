"""End-to-end prospective experiment on synthetic records. No network or model."""

from __future__ import annotations

import json
import sys
import zlib
from statistics import mean

BASE = "raw-order"
ARMS = {"raw-order": (1, False), "deep": (9, False), "sorted": (1, True), "combined": (9, True)}
SPLITS = {
    "pilot": [str(n) for n in range(1, 5)],
    "development": [str(n) for n in range(21, 33)],
    "validation": [str(n) for n in range(51, 63)],
}
PROVENANCE = {"source": "comparison.py", "version": 1, "zlib": zlib.ZLIB_RUNTIME_VERSION}
SOURCE = "Python zlib manual, https://docs.python.org/3/library/zlib.html"


def score(arm, n, reverse=False):
    level, sort = ARMS[arm]
    data = [dict(key=k % 13, value=(k * int(n) + 7) % 103) for k in range(500 + int(n))]
    if reverse:
        data.reverse()
    if sort:
        data.sort(key=lambda x: x["key"])
    raw = json.dumps(data).encode()
    output = zlib.compress(raw, level)
    if zlib.decompress(output) != raw:
        raise ValueError("round-trip failure")
    return len(output)


def evaluate(arms, split):
    return {k: {n: score(k, n) for n in SPLITS[split]} for k in arms}


def run(p):
    stage = p["stage"]
    ids = {r["stage"]: r["id"] for r in p["history"]}

    def get(k):
        return p["artifacts"][ids[k]]

    winner = p.get("winner")
    if stage == "scope":
        return {
            "sources": [SOURCE],
            "gap": "Relative size on synthetic unordered record collections.",
            "alternatives": ["ordering", "search depth"],
        }
    if stage == "protocol":
        return {
            "metric": "bytes",
            "direction": "min",
            "min_gain": 1,
            "baseline": BASE,
            "splits": SPLITS,
            "controls": "Preserve records; verify exact round trip for each serialization. Order is unimportant.",
        }
    if stage == "ideas":
        names = ["deep", "sorted"]
        if "critique" in ids:
            names.append("combined")
        return {
            "candidates": [
                {
                    "id": k,
                    "hypothesis": f"Level {ARMS[k][0]}, sort={ARMS[k][1]} saves bytes.",
                    "falsifier": "Nonpositive mean saving versus baseline",
                }
                for k in names
            ],
            "rationale": "Compare separate factors, then investigate their combination.",
        }
    if stage == "critique":
        ranks = get("experiment")["_evaluation"]["ranking"]
        return {
            "assessment": f"Leading method: {ranks[0]['id']}. Test interaction before freezing.",
            "risks": "Order-dependent use cases excluded.",
        }
    if stage == "freeze":
        return {
            "winner": winner,
            "rationale": "Largest development mean reduction.",
            "limitations": "No runtime trade-off measured.",
        }
    if stage == "draft":
        result = get("validate")["_evaluation"]["ranking"][0]
        report = f"{winner}: {result['gain']:.3f} mean bytes saved across {result['n']} held-out samples."
        if "supplement" in ids:
            report += f" Reversed input: {get('supplement')['observations']['gain']:.3f} bytes on development data."
        return {
            "report": report,
            "evidence_ids": [
                ids[k]
                for k in ("protocol", "experiment", "ablation", "freeze", "validate", "supplement")
                if k in ids
            ],
            "limitations": get("validate")["limitations"],
        }
    if stage == "review":
        return {
            "assessment": "Check reversed order on development units.",
            "risks": "Possible ordering effects",
            "supplement": None if "supplement" in ids else "What if inputs arrive reversed?",
        }
    if stage == "supplement":
        return {
            "question": get("review")["supplement"],
            "provenance": PROVENANCE,
            "observations": {
                "gain": mean(
                    score(BASE, n, True) - score(winner, n, True) for n in SPLITS["development"]
                )
            },
        }
    if stage == "meta_review":
        if "supplement" not in ids or "Reversed input" not in get("draft")["report"]:
            raise ValueError("Missing sensitivity result")
        return {
            "assessment": "Sensitivity included.",
            "unresolved": "Transfer to real data unknown.",
        }
    if stage == "audit":
        validation = get("validate")["scores"]
        diff = mean(validation[BASE][i] - validation[winner][i] for i in SPLITS["validation"])
        return {
            "replay_scores": evaluate(get("experiment")["scores"], "development"),
            "protocol_check": get("protocol")["splits"] == SPLITS,
            "source_check": get("scope")["sources"] == [SOURCE],
            "method_check": all(x == PROVENANCE for x in get("validate")["provenance"].values())
            and f"{diff:.3f} mean" in get("draft")["report"],
            "notes": "Local reproducibility and source identity checks only. No external peer review.",
        }
    raise ValueError("Unknown stage")


if __name__ == "__main__":
    packet = json.load(sys.stdin)
    first = packet["stage"] == "critique" and "combined" not in packet["arms"]
    print(
        json.dumps(
            {
                "result": run(packet),
                "action": "revise" if first else "advance",
                "usage": {"cost_usd": 0},
            }
        )
    )

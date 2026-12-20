"""Offline example adapter. Run via worker with compression.json."""

import json
import statistics
import sys
import zlib


def measure(start):
    rows = []
    for i in range(start, start + 8):
        raw = json.dumps(
            [{"station": j % 5, "value": (i * j) % 97} for j in range(400 + i)]
        ).encode()
        rows.append(
            {
                "sample": i,
                "raw": len(raw),
                "level1": len(zlib.compress(raw, 1)),
                "level9": len(zlib.compress(raw, 9)),
            }
        )
    return rows


def gain(rows):
    return statistics.median(r["level1"] - r["level9"] for r in rows)


def run(job):
    stage = job["stage"]
    latest = {item["stage"]: item["id"] for item in job["history"]}

    def artifact(name):
        return job["artifacts"][latest[name]]

    if stage == "scope":
        return {
            "sources": ["Python zlib runtime", "synthetic JSON generator in compression.py"],
            "gap": "Compare file sizes on this synthetic workload only.",
            "alternatives": ["Compression level may not matter for these small records."],
        }
    if stage == "design":
        return {
            "hypothesis": "The median paired byte saving at level 9 is positive.",
            "baseline": "zlib level 1",
            "protocol": "Same raw bytes per pair. Eight generated samples numbered 1..8.",
            "validation_plan": "Repeat on samples 101..108 once. Report both signs.",
        }
    if stage in ("experiment", "validate"):
        start = 1 if stage == "experiment" else 101
        rows = measure(start)
        return {
            "method": "zlib levels 1 and 9",
            "observations": rows,
            "median_bytes_saved": gain(rows),
            "provenance": {
                "generator": "compression.py:measure",
                "start": start,
                "zlib": zlib.ZLIB_RUNTIME_VERSION,
            },
            "limitations": "Synthetic samples from a single generator. No speed comparison.",
        }
    if stage == "critique":
        if artifact("experiment")["observations"] != measure(1):
            raise ValueError("Development results did not reproduce")
        return {
            "assessment": "Reproduced all development pairs.",
            "risks": "Same generator across both splits.",
        }
    if stage == "draft":
        a, b = (artifact(name) for name in ("experiment", "validate"))
        return {
            "report": f"Median bytes saved by level 9 versus 1: development {a['median_bytes_saved']}, validation {b['median_bytes_saved']}.",
            "evidence_ids": [latest["experiment"], latest["validate"]],
            "limitations": b["limitations"],
        }
    if stage == "review":
        first, second = measure(1), measure(101)
        if (
            first != artifact("experiment")["observations"]
            or second != artifact("validate")["observations"]
        ):
            raise ValueError("Failed reproduction")
        if (
            f"development {gain(first)}, validation {gain(second)}."
            not in artifact("draft")["report"]
        ):
            raise ValueError("Unsupported draft numbers")
        return {
            "assessment": "Recomputed both sets of sizes and medians and checked report values.",
            "unresolved": "External validity on other data is unknown.",
        }
    raise ValueError("Unknown stage")


if __name__ == "__main__":
    print(json.dumps({"result": run(json.load(sys.stdin))}))

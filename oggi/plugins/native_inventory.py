"""The public issue #2 scope is distinct from the historical local catalogue."""

import csv
from pathlib import Path

from .tbtools_map import records


def manifests():
    from oggi.agents.tools.categories import catalog

    specs = {t["name"]: t for g in catalog() for t in g["tools"]}
    local = {r["row"]: r for r in records()}
    with Path(__file__).with_name("tbtools_nonpro.tsv").open(encoding="utf-8") as f:
        for item in csv.DictReader(f, delimiter="\t"):
            i = int(item["row"])
            row = local[i]
            if (row["code"], row["name"]) != (item["code"], item["name"]):
                raise ValueError(f"Store snapshot mismatch at #{i}")
            name = row["command"]
            dep = item["dependencies"]
            mode = "native Rust"
            if i in (35, 48, 68, 94, 95, 96, 97, 98, 102, 103, 104, 109):
                mode = "network / local reports"
            elif i in (4, 6, 7, 8, 13):
                mode = "R / local reports"
            elif dep:
                mode = "CLI wrapper / local reports"
            if not name:
                mode = "unavailable"
            reason = {
                "未接入": "No native implementation",
                "部分": "Only part of the original workflow is implemented",
                "辅助": "Existing output only",
                "稳定性待验证": "FASP sessions still fail intermittently",
                "其他": "Original game, not a parity port",
            }.get(row["scope"], "No shared TBtools-II reference fixture verified")
            if i in (16, 56):
                dep = ""
                mode = "native Rust"
                reason = "Optional engine excluded. Native file mode only"
            batch = {
                "native Rust": "native",
                "CLI wrapper / local reports": "external",
                "network / local reports": "network",
                "R / local reports": "r",
                "unavailable": "blocked",
            }[mode]
            # Review cohorts follow the store workflow, even for file-only ports.
            if i in (16, 56):
                batch = "external"
            yield _describe(
                batch,
                row["en"],
                f"store:{i}",
                item["code"],
                row["name"],
                item["category"],
                mode,
                name,
                dep,
                specs,
                row["preset"],
                reason,
            )


def _describe(batch, coverage, uid, code, label, category, kind, name, dep, specs, preset, reason):
    spec = specs[name] if name else {}
    return {
        "id": uid,
        "batch": batch,
        "coverage": coverage,
        "code": code,
        "name": label,
        "category": category,
        "implementation": kind,
        "command": name or None,
        "inputs": spec.get("input_en"),
        "outputs": spec.get("output_en"),
        "parameters": spec.get("fields", []),
        "preset": preset,
        "dependencies": dep or None,
        "upstream_version": "unverified" if dep else None,
        "licence": "upstream unverified",
        "status": "blocked",
        "reason": reason,
        "pr": "https://github.com/liushuotong/oggi/pull/5" if name else None,
        "owner": "YaochangLiu" if name else None,
    }

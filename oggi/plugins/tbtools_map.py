"""Crosswalk from TBtools store rows to OGGI commands."""

import csv
import json
import re
from pathlib import Path

SOURCE = Path(__file__).with_suffix(".tsv")
SCOPES = {
    "核心": ("核心或已接入", "Core or integrated"),
    "已接入": ("核心或已接入", "Core or integrated"),
    "部分": ("部分", "Partial"),
    "文件处理": ("辅助", "File handling only"),
    "稳定性待验证": ("稳定性待验证", "Transfer stability unverified"),
    "后端待实测": ("后端待实测", "Backend transfer unverified"),
    "认证失败": ("认证失败", "Aspera authentication failed"),
    "独立游戏": ("其他", "Independent game"),
    "暂缓": ("未接入", "Unavailable"),
}


# Key by store row and command together. Store IDs alone are not unique.
_PRESETS = {
    (8, "count-contrast"): {"batch": "both", "r-profile": "auto"},
    (13, "count-contrast"): {"deseq2": True, "r-profile": "auto"},
    (35, "interpro-table"): {"architecture": True, "evidence": "smart"},
    (48, "interpro-table"): {"architecture": True, "evidence": "ipr"},
    (70, "plant-landmarks"): {"sliding": True},
    (71, "plant-landmarks"): {"sliding": True, "ends": True},
    (97, "ena-transfer"): {"protocol": "aspera", "file-group": "fastq"},
    (98, "ena-transfer"): {"protocol": "aspera"},
}


def preset_args(preset):
    return " ".join(
        "--" + k + ("" if v is True else " " + v) for k, v in preset.items()
    )


def records():
    result = []
    with SOURCE.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.reader(source, delimiter="\t")
        next(rows)
        for row, code, name, status, command, detail in rows:
            scope, english = next(
                v for suffix, v in SCOPES.items() if status.endswith(suffix)
            )
            result.append(
                {
                    "row": int(row),
                    "preset": dict(_PRESETS.get((int(row), command), {})),
                    "code": code,
                    "name": name,
                    "status": status,
                    "command": command,
                    "detail": detail,
                    "scope": scope,
                    "en": english,
                }
            )
    return result


def step_origin(tool, ref):
    """Resolve a store reference without deriving or overriding any arguments."""
    if (not isinstance(ref, dict) or set(ref) - {"row", "code", "name"}
            or type(ref.get("row")) is not int or not isinstance(ref.get("code"), str)):
        raise ValueError("Invalid TBtools step reference.")
    for entry in records():
        if (entry["row"] == ref["row"] and entry["code"] == ref["code"]
                and tool and entry["command"] == tool):
            if "name" in ref and ref["name"] != entry["name"]:
                raise ValueError("TBtools plugin name does not match the store row.")
            return {k: entry[k] for k in ("row", "code", "name")}
    raise ValueError("TBtools store row does not match this tool.")


def search(query):
    def key(s):
        return re.sub(r"[\s._-]+", "", s.lower())

    query = query.strip()
    if query.startswith("#"):
        return [r for r in records() if query == f"#{r['row']}"]
    needle = key(query)
    return [
        r
        for r in records()
        if not query
        or (
            needle
            and any(
                needle in key(r[k]) for k in ("code", "name", "command", "scope", "en")
            )
        )
    ]


def describe(query):
    rows = search(query)
    if not rows:
        return "No matching TBtools store entry. Do not infer a command."
    lines = ["OGGI mappings only. Check scope and command help before planning."]
    if len(rows) > 1:
        lines.append(
            "Multiple matches. Clarify by original name or #row before planning."
        )
    for r in rows:
        action = "help tool=" + r["command"] if r["command"] else "Unavailable"
        lines.append(
            f"#{r['row']} {r['code']} {r['name']} [{r['scope']} / {r['en']}] {action}"
        )
        if r["preset"]:
            lines.append(
                "Suggested options for this store entry: " + preset_args(r["preset"])
            )
        if len(rows) <= 10:
            lines.append(r["detail"])
    return "\n".join(lines)


def add_parser(sp):
    parser = sp.add_parser(
        "tbtools-map", help="look up TBtools names, IDs and OGGI equivalents"
    )
    parser.add_argument(
        "query", nargs="?", default="", help="name, ID, command or '#row'"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true")
    mode.add_argument("--manifest", action="store_true", help="Issue #2 native scope and parameter schemas (JSON)")
    mode.add_argument(
        "--form", metavar="FILE.json",
        help="export one OGGI desktop form for an unambiguous query, e.g. '#35'",
    )
    mode.add_argument(
        "-o", "--output", help="export the full runtime audit to a new HTML or TSV file"
    )

    def run(args):
        if args.manifest:
            from .native_inventory import manifests
            items = list(manifests())
            if args.query:
                q = args.query.casefold().strip()
                items = [m for m in items if q in (m["id"].casefold(), m["code"].casefold(),
                         m["name"].casefold(), (m["command"] or "").casefold(), m["id"].replace("store:", "#"))]
                if not items:
                    parser.error("No matching entry in the non-Pro migration scope")
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return
        if args.form is not None:
            from tempfile import TemporaryDirectory

            from oggi import command_parser

            rows = search(args.query)
            if len(rows) != 1:
                choices = ", ".join(f"#{r['row']}" for r in rows[:10])
                parser.error("Choose exactly one store row" + (f" ({choices})" if choices else ""))
            row = rows[0]
            if not row["command"]:
                parser.error(f"Unavailable store row #{row['row']}")
            with TemporaryDirectory(prefix="oggi-form-") as folder:
                source = Path(folder, "selection.txt")
                source.write_text(f"#{row['row']}\n", encoding="utf-8")
                form = command_parser("form-builder").parse_args(
                    ["--input", str(source), "--store-forms", "--oggi-form", "-o", args.form]
                )
                return form.func(form)
        if args.output is not None:
            if args.query:
                parser.error("full audit export does not accept a search query")
            from oggi import command_parser

            audit = command_parser("plugin-status").parse_args(
                ["--input", str(SOURCE), "-o", args.output]
            )
            return audit.func(audit)
        print(
            json.dumps(search(args.query), ensure_ascii=False)
            if args.json
            else describe(args.query)
        )

    parser.set_defaults(func=run)

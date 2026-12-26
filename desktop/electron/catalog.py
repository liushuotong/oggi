"""Serialize the offline tool catalog and its TBtools store presets."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from oggi.agents.tools.categories import catalog
from oggi.desktop.presets import template
from oggi.plugins.native_reports import REPORTS
from oggi.plugins.rust_suite import field, flag
from oggi.plugins.tbtools_map import records


def desktop_catalog():
    groups = catalog(desktop=True)
    tools = {tool["name"]: tool for group in groups for tool in group["tools"]}
    plugins = []
    for report in REPORTS:
        fields = [field("input", "输入文件", "Input file", kind="file")]
        if "--title" in report.parameters:
            fields.append(field("title", "图标题", "Title", ""))
        if "--no-header" in report.parameters:
            fields.append(flag("no-header", "输入无表头", "Headerless input"))
        fields.append(field("output", "新文件路径", "New output path"))
        tools[report.name]["fields"] = fields
        plugins.append(dict(command=report.name))
    for entry in records():
        command = entry["command"]
        if not command:
            continue
        preset = entry["preset"]
        if command == "table-join":
            preset = {**preset, "backend": "rust"}
        if not tools[command]["fields"]:
            raise ValueError(f"Missing plugin form for {command}")
        origin = {key: entry[key] for key in ("row", "code", "name")}
        plugins.append(dict(command=command, origin=origin, preset=preset))
    return dict(groups=groups, plugins=plugins,
                zh=template(lambda a, b: a), en=template(lambda a, b: b))


if __name__ == "__main__":
    out = Path(__file__).resolve().parent / "build/catalog.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(desktop_catalog(), ensure_ascii=False), encoding="utf8")

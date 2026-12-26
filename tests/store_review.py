"""Render the four review tables from a successful trace_rust_execution.py run."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from oggi.plugins.native_inventory import manifests
from oggi.plugins.tbtools_map import preset_args


BATCHES = {
    "native": ("Local Rust tools", "Local file and report operations, including two independent games."),
    "external": ("External tools and report readers", "Some commands only read existing results. Rows 16 and 56 have local file modes only. No Java engines are shipped."),
    "network": ("Network, transfer and offline tools", "Local modes and test doubles do not verify live providers. Rows 97 and 98 share one transfer command. Row 104 plays user-selected local files only."),
    "r": ("R tools and local reports", "The R modes require a separate local runtime and packages. Local reports do not reproduce interactive Shiny applications."),
}


def render(trace):
    if trace["skipped"] or not trace["tests"]:
        raise ValueError("A complete run with no skips is required")
    rows = list(manifests())
    for key, (title, note) in BATCHES.items():
        batch = [item for item in rows if item["batch"] == key]
        commands = {item["command"] for item in batch}
        lines = [
            "# " + title, "",
            f"{len(batch)} store entries · {len(commands)} commands · [Overview](../tbtools-store-ports.md)", "",
            note, "",
            "Each link identifies a passing test with nonempty native output for the command. "
            "Shared commands may use different presets. These checks do not establish TBtools-II parity. "
            "Run `oggi COMMAND --help` for required arguments. Dependency versions and licences remain unverified.", "",
            "| Store entry | Command and preset | Input → output | Dependencies listed | Scope | Example test |",
            "|---|---|---|---|---|---|",
        ]
        for item in batch:
            command = item["command"]
            tests = trace["commands"][command]
            test = min(tests, key=lambda t: ("test_agent" in t, -tests[t], t))
            module, _, method = test.split(".")
            source = f"tests/{module}.py"
            if not (ROOT / source).is_file():
                raise ValueError(source)
            args = (command + " " + preset_args(item["preset"])).strip()
            scope = item["coverage"]
            if item["id"] in ("store:16", "store:56", "store:104"):
                scope = "Local only"
            cells = [
                f'{item["id"]} · {item["code"]} {item["name"]}',
                f"`{args}`", f'{item["inputs"]} → {item["outputs"]}',
                item["dependencies"] or "—", scope, f"[{method}](../../{source})",
            ]
            lines.append("| " + " | ".join(cell.replace("|", "&#124;") for cell in cells) + " |")
        yield key, "\n".join(lines) + "\n"


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for key, content in render(data):
        (ROOT / f"docs/store/{key}.md").write_text(content, encoding="utf-8")

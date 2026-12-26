"""Optional developer comparison with OGGI's bundled Java reference, never run at startup."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]


from oggi import command_parser
from oggi.plugins.native_reports import REPORTS

EXTRA = {r.name: r.label for r in REPORTS}
FIXTURES = ROOT / "tests/fixtures/native_reports"

ADDITIONAL = {
    "busco-review": [
        "a\tComplete\nb\tDuplicated\nc\tFragmented\nd\tMissing\n",
        "x\tComplete\r\ny\tComplete\r\nz\tComplete\r\n",
        "a\tMissing\na\tComplete\n",
    ],
    "plant-go-slim": [
        "x\tGO:0000166,GO:0000166\ny\tGO:0000166\n",
        "#line\nx\tGO:9999999\tGO:8888888\r\n",
        "x\tGO:00001661\n",
    ],
    "kegg-ko-counts": [
        "x\tK00002\tK00001\ny\tK00002\r\n",
        "#x\tK00002\nx\tK00011;K00011\n",
        "x\tK000012 _K00002\n",
    ],
}


def check(tool, folder):
    name = EXTRA[tool]
    inject = folder / "PluginInject.java"
    inject.write_text(
        'package Plugin; public class PluginInject { public String getPluginName() { return "'
        + name
        + '"; } }',
        encoding="utf-8",
    )
    harness = folder / "Harness.java"
    harness.write_text(
        "import java.nio.file.Path; class Harness { public static void main(String[] a) "
        "throws Exception { Plugin.ReportCore.process(Path.of(a[0]), Path.of(a[1])); } }",
        encoding="utf-8",
    )
    subprocess.run(
        [
            "javac",
            "--release",
            "11",
            "-d",
            folder,
            inject,
            harness,
            ROOT / "packaging/addons/ReportCore.java",
        ],
        check=True,
    )
    shutil.copyfile(ROOT / "tbtools_rs/src/goslim_plant.tsv", folder / "plant.tsv")
    for index, data in enumerate(
        [(FIXTURES / tool / "valid.tsv").read_text(encoding="utf-8"), *ADDITIONAL[tool]]
    ):
        source = folder / "source.tsv"
        reference = folder / f"reference-{index}.tsv"
        actual = folder / f"actual-{index}.tsv"
        source.write_bytes(data.encode())
        result = subprocess.run(
            ["java", "-cp", folder, "Harness", source, reference],
            capture_output=True,
            check=False,
        )
        args = command_parser(tool).parse_args(
            ["--input", str(source), "-o", str(actual)]
        )
        try:
            args.func(args)
        except SystemExit as error:
            if not (
                error.code
                and result.returncode
                and b"java.io.IOException" in result.stderr
                and not actual.exists()
                and not reference.exists()
                and index == 3
            ):
                raise
        else:
            result.check_returncode()
            if (
                index == 0
                and reference.read_bytes()
                != (FIXTURES / tool / "expected.tsv").read_bytes()
            ):
                raise ValueError(f"Stale reference fixture for {tool}")
            if index == 3 or actual.read_bytes() != reference.read_bytes():
                raise ValueError(f"Output mismatch for {tool}, case {index}")
        if source.read_bytes() != data.encode():
            raise ValueError("Input changed")
        print(f"PASS {tool} {index}")


if __name__ == "__main__":
    if os.environ.get("JAVA_HOME"):
        os.environ["PATH"] = (
            str(Path(os.environ["JAVA_HOME"]) / "bin") + os.pathsep + os.environ["PATH"]
        )
    for command in ADDITIONAL:
        with tempfile.TemporaryDirectory() as temp:
            check(command, Path(temp).resolve())

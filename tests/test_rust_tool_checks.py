"""Static tool checks must never combine packages from distinct profiles."""
import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "Package\tVersion\tDepends\tImports\tLinkingTo\n"
R = "R\t4.5.0\t\t\t\n"
DE = "DESeq2\t1.1\t\t\t\n"
EDGE = "edgeR\t1.0\t\t\t\n"
CELLS = "".join(f"{k}\t5.0\t\t\t\n" for k in ("Seurat", "SeuratObject", "uwot", "RANN"))


@unittest.skipUnless(executable(), "requires Rust")
class ToolChecks(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "list").write_text("R\n")
        self.out = self.root / "report.zip"

    def snapshot(self, name, default, seurat):
        path = self.root / name
        with ZipFile(path, "w") as z:
            for key, data in (("default", default), ("seurat", seurat)):
                z.writestr(key + ".tsv", HEADER + (R + data if data is not None else ""))
            z.writestr("tools.tsv", "do not trust")
        return str(path)

    def call(self, default, seurat=None, before=None, enabled=True):
        flags = ["--from-snapshot", self.snapshot("current.zip", default, seurat)]
        if enabled:
            flags.append("--tool-checks")
        if before:
            flags += ["--baseline-snapshot", self.snapshot("before.zip", *before)]
        args = command_parser("r-packages").parse_args(
            ["--input", str(self.root / "list"), *flags, "-o", str(self.out)]
        )
        with patch("oggi.plugins.rust_suite.resolve_program", side_effect=AssertionError("no R")):
            args.func(args)
        with ZipFile(self.out) as z:
            if not enabled:
                self.assertNotIn("tools.tsv", z.namelist())
                self.assertNotIn("tools.html", z.namelist())
                return {}
            self.assertIn(b"tools.html", z.read("index.html"))
            rows = list(csv.DictReader(z.read("tools.tsv").decode().splitlines(), delimiter="\t"))
            self.assertEqual(len(rows), 12)
            return {(r["profile"], r["option"]): r for r in rows}

    def test_split(self):
        r = self.call(DE, EDGE)
        for profile in ("default", "seurat"):
            self.assertEqual(r[profile, "--batch both"]["status"], "blocked")
        self.assertEqual(r["default", "--deseq2"]["status"], "satisfied")
        self.assertEqual(r["seurat", "--batch edgeR"]["status"], "satisfied")

    def test_both(self):
        r = self.call(DE + EDGE)
        self.assertEqual(r["default", "--batch both"]["status"], "satisfied")
        self.assertEqual(r["seurat", "--batch both"]["status"], "unavailable")

    def test_transitive(self):
        r = self.call(DE.replace("1.1\t", "1.1\tX (>= 2)") + "X\t1\t\t\t\n")
        self.assertIn("DESeq2 (blocked)", r["default", "--deseq2"]["problems"])

    def test_minimum(self):
        r = self.call(CELLS.replace("5.0", "4.99", 1), CELLS)
        self.assertIn("Seurat (<5.0)", r["default", "--seurat"]["problems"])
        self.assertEqual(r["seurat", "--seurat"]["status"], "satisfied")

    def test_partial(self):
        r = self.call(CELLS.split("RANN")[0])
        self.assertEqual(r["default", "--seurat"]["problems"], "RANN (missing)")

    def test_changes(self):
        r = self.call(DE, EDGE, (EDGE, DE))
        self.assertEqual(r["default", "--deseq2"]["transition"], "recovered")
        self.assertEqual(r["seurat", "--deseq2"]["transition"], "regressed")
        self.assertEqual(r["seurat", "--batch both"]["transition"], "unchanged")
        self.assertIn("edgeR", r["seurat", "--batch both"]["previous_problems"])

    def test_profiles(self):
        r = self.call(None, EDGE, (DE, None))
        self.assertEqual(r["default", "--dynamic"]["transition"], "profile_lost")
        self.assertEqual(r["seurat", "--dynamic"]["transition"], "profile_gained")

    def test_no_baseline(self):
        r = self.call("dynamicTreeCut\t1.1\t\t\t\n")
        self.assertEqual(r["default", "--dynamic"]["status"], "satisfied")
        self.assertEqual(r["default", "--dynamic"]["transition"], "no_baseline")

    def test_legacy(self):
        self.call(DE, enabled=False)

    def test_mode(self):
        for flags in ([], ["--runtime-report"]):
            args = command_parser("r-packages").parse_args(
                ["--input", str(self.root / "list"), "--tool-checks", *flags, "-o", str(self.out)]
            )
            with self.assertRaises(SystemExit):
                args.func(args)
            self.assertFalse(self.out.exists())

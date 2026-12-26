"""Compare two dependency snapshots without running package code."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "Package\tVersion\tDepends\tImports\tLinkingTo\n"
R = "R\t4.4.1\t\t\t\n"
A = "A\t1\tB (>= 1.10)\t\t\n"
GOOD = A + "B\t1.10\t\t\t\n"
BAD = A + "B\t1.9\t\t\t\n"


@unittest.skipUnless(executable(), "requires Rust")
class SnapshotCompare(unittest.TestCase):
    def call(self, first=GOOD, second=BAD, old="", new="", offline=True):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / "packages.txt").write_text("A\n")
            for n, text, alt in [("a", first, old), ("b", second, new)]:
                with ZipFile(p / (n + ".zip"), "w") as z:
                    z.writestr("default.tsv", HEADER + R + text)
                    z.writestr("seurat.tsv", HEADER + alt)
                    z.writestr("checks.tsv", "forged")
            flags = ["--from-snapshot", str(p / "b.zip")] if offline else []
            args = command_parser("r-packages").parse_args(
                [
                    "--input",
                    str(p / "packages.txt"),
                    "--baseline-snapshot",
                    str(p / "a.zip"),
                    *flags,
                    "-o",
                    str(p / "out.zip"),
                ]
            )
            with (
                patch(
                    "oggi.plugins.rust_suite.resolve_program",
                    side_effect=AssertionError("offline"),
                ),
                patch(
                    "oggi.plugins.rust_suite.seurat_runtime",
                    side_effect=AssertionError("offline"),
                ),
            ):
                args.func(args)
            with ZipFile(p / "out.zip") as z:
                return {n: z.read(n).decode() for n in z.namelist()}

    def test_regression(self):
        z = self.call()
        self.assertIn("default\tA\tok\tblocked\t0\t1\tregressed", z["impact.tsv"])
        self.assertIn("B\t1.10\t1.9\tdowngraded", z["changes.tsv"])
        self.assertIn("A -> B", z["issues.tsv"])
        self.assertNotIn("forged", z["baseline/checks.tsv"])

    def test_recovery(self):
        z = self.call(BAD, GOOD)
        self.assertIn("recovered", z["impact.tsv"])
        self.assertIn("upgraded", z["changes.tsv"])
        self.assertIn("A -> B", z["baseline/issues.tsv"])

    def test_version_equivalence(self):
        z = self.call(GOOD, GOOD.replace("1.10\t", "1.10-0\t"))
        self.assertNotIn("default", z["changes.tsv"])
        self.assertIn("passing", z["impact.tsv"])

    def test_declarations(self):
        z = self.call(GOOD, GOOD.replace(">= 1.10", "< 1.10"))
        self.assertIn(
            "dependencies\tDepends: B >= 1.10\tDepends: B < 1.10", z["changes.tsv"]
        )

    def test_added_removed(self):
        z = self.call(GOOD, "C\t1\t\t\t\n")
        self.assertIn("A\t1\t\tremoved", z["changes.tsv"])
        self.assertIn("C\t\t1\tadded", z["changes.tsv"])

    def test_lost_profile(self):
        z = self.call(old=R + GOOD)
        self.assertIn("profile_lost", z["impact.tsv"])
        self.assertNotIn("\tremoved\t", z["changes.tsv"])

    def test_new_profile(self):
        z = self.call(new=R + GOOD)
        self.assertIn("profile_gained", z["changes.tsv"])
        self.assertNotIn("recovered", z["impact.tsv"])

    def test_both_missing(self):
        z = self.call("", "")
        self.assertIn("unresolved", z["impact.tsv"])
        self.assertIn("unavailable", z["impact.tsv"])

    def test_bad_baseline(self):
        with self.assertRaises(SystemExit):
            self.call(GOOD + GOOD)

    def test_baseline_requires_mode(self):
        with self.assertRaises(SystemExit):
            self.call(offline=False)

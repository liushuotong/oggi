"""Profile checks and display settings for archived reports."""

import csv
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree
from zipfile import ZipFile

from test_rust_instrument_qc import fixture

from oggi import command_parser

CONFIG = """[other]
mode = total
[peaksfit]
blockinfo = unused.csv
savefig = other.svg
mode = average
bins_number = 12
area = 0.2,0.6
figsize = 8,5
fontsize = 9
"""


def samples(root):
    with ZipFile(root / "qc.zip", "w") as z:
        z.writestr("a.ab1", fixture())
        z.writestr("b.ab1", fixture(q20=1, omit=((b"CRLn", 1),)))
    with ZipFile(root / "reports.zip", "w") as z:
        z.writestr("manifest.tsv", "left\tright\tfile\nA\tB\tone\nA\tC\ttwo\n")
        z.writestr(
            "one", "1 5 7 3 5 5 99 10 20 50 25 a b\n4 8 10 14 5 5 97 10 20 50 25 a b\n"
        )
        z.writestr("two", "1 1 2 2 1 1 99 10 5 10 20 c d\n")
    (root / "values.csv").write_text("ks_average\n0.1\n0.2\n0.4\n0.6\n0.9\n")
    (root / "settings.conf").write_text(CONFIG)
    return {
        21: (
            "abif-quality",
            "qc.zip",
            "--instrument-qc --qc-bands qv20:2:3,crl:3:4,trace:26:30",
        ),
        65: ("set-similarity", "reports.zip", "--comparisons --coverage-matrix"),
        67: (
            "lens-compare",
            "values.csv",
            "--peak-fit histogram --fit-config settings.conf",
        ),
    }


def rows(z, key):
    return list(csv.DictReader(io.StringIO(z[key].decode()), delimiter="\t"))


class Reports(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.spec = samples(self.root)
        self.i = 0

    def invoke(self, i, opts=None):
        tool, path, flags = self.spec[i]
        args = (opts if opts is not None else flags).split()
        if "--fit-config" in args:
            args[args.index("--fit-config") + 1] = str(self.root / "settings.conf")
        self.i += 1
        out = self.root / f"{self.i}.zip"
        ns = command_parser(tool).parse_args(
            ["--input", str(self.root / path), *args, "-o", str(out)]
        )
        ns.func(ns)
        with ZipFile(out) as z:
            return {name: z.read(name) for name in z.namelist()}

    def test_verdicts(self):
        z = self.invoke(21)
        original = self.invoke(21, "--instrument-qc")
        self.assertNotIn("qc-bands.tsv", original)
        for k in original:
            self.assertEqual(original[k], z[k])
        data = rows(z, "qc-bands.tsv")
        self.assertEqual(
            [r["profile"] for r in data],
            ["Check", "Pass", "Fail", "unavailable", "Fail", "Fail"],
        )
        self.assertEqual(data[3]["comparison"], "unavailable")
        self.assertEqual(data[4]["comparison"], "disagree")
        self.assertNotIn(b"private", z["qc-bands.tsv"])

    def test_bands_rejections(self):
        for case in [
            "qv20:2:2",
            "trace:5:1",
            "crl:1:2,crl:2:3",
            "other:2:3",
            "qv20:-1:4",
        ]:
            with self.subTest(case=case), self.assertRaises(SystemExit):
                self.invoke(21, "--instrument-qc --qc-bands " + case)

    def test_matrix(self):
        z = self.invoke(65)
        a, b, c = rows(z, "coverage-matrix.tsv")
        self.assertEqual(
            (a["A"], a["B"], b["A"], b["C"], c["B"]), ("-", "0.4", "0.5", "NA", "NA")
        )
        groups = rows(z, "coverage-groups.tsv")
        self.assertAlmostEqual(float(groups[0]["mean"]), 0.225)
        self.assertEqual(groups[1]["missing"], "1")
        self.assertEqual(groups[1]["mean"], "0.5")
        self.assertIn(b"coverage-matrix.html", z["index.html"])
        self.assertNotIn("coverage-matrix.tsv", self.invoke(65, "--comparisons"))

    def test_settings(self):
        z = self.invoke(67)
        settings = rows(z, "fit-summary.tsv")[0]
        self.assertEqual(
            [settings[k] for k in ("series", "samples", "excluded", "bins")],
            ["average", "3", "2", "12"],
        )
        self.assertFalse((self.root / "other.svg").exists())
        self.assertNotIn(b"unused.csv", z["peaksfit.conf"])
        self.assertEqual(ElementTree.fromstring(z["ks-fit.svg"]).get("width"), "8in")
        (self.root / "settings.conf").write_bytes(z["peaksfit.conf"])
        self.assertEqual(z["histogram.tsv"], self.invoke(67)["histogram.tsv"])
        self.assertIn(
            "fit-summary.tsv",
            self.invoke(67, "--peak-fit gaussian --fit-config settings.conf"),
        )

    def test_upstream_example_keys(self):
        cfg = self.root / "settings.conf"
        cfg.write_text(CONFIG + "ks_area=0,10\nshadow=true\nhistogram_only=yes\n")
        z = self.invoke(67)
        self.assertIn(b"ks_area,shadow", z["peaksfit.conf"])
        self.assertEqual(rows(z, "fit-summary.tsv")[0]["samples"], "3")
        with self.assertRaisesRegex(SystemExit, "histogram_only"):
            self.invoke(67, "--peak-fit gaussian --fit-config settings.conf")

    def test_invalid_settings(self):
        for extra in [
            "mode = total",
            "unrecognized = yes",
            "[peaksfit]",
            "fontsize = NaN",
            "x" * 65537,
        ]:
            (self.root / "settings.conf").write_text(CONFIG + extra)
            with self.subTest(case=extra[:20]), self.assertRaises(SystemExit):
                self.invoke(67)

    def test_mode_checks(self):
        for i, flags in [
            (21, "--qc-bands crl:1:3"),
            (65, "--coverage-matrix"),
            (67, "--fit-config settings.conf"),
            (67, "--peak-fit histogram --fit-config settings.conf --fit-bins 10"),
        ]:
            with self.subTest(i=i), self.assertRaises(SystemExit):
                self.invoke(i, flags)

"""WGDI ksfigure import, plotting and interchange."""
import csv
import io
import math
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from oggi import command_parser

HEADER = "name,color,linestyle,linewidth,,,\n"
ROW = "A,#008080,--,2,1,0.5,0.25\n"
SUMMARY = "series\tstatus\tamplitude\tcenter\twidth\naverage\tok\t1\t0.5\t0.25\n"


class Figure(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "plot.zip"

    def invoke(self, source, *flags):
        if isinstance(source, str):
            path = self.root / "input.csv"
            path.write_text(source)
        else:
            path = source
        args = command_parser("lens-compare").parse_args([
            "--input", str(path), "--peak-fit", "figure", "--peak-end", "1",
            *flags, "-o", str(self.out)
        ])
        args.func(args)
        with ZipFile(self.out) as z:
            self.svg = z.read("ks-figure.svg").decode()
            ElementTree.fromstring(self.svg)
            self.normalized = z.read("ksfit.csv").decode()
            self.raw = z.read("curves.tsv").decode()
            return list(csv.DictReader(io.StringIO(self.raw), delimiter="\t"))

    def test_sum_and_roundtrip(self):
        data = self.invoke("name,color,linestyle,linewidth,,,,,,\n"
                           "A,#008080,--,2,1,0.5,0.25,2,0.75,0.125\n"
                           "B,r,:,1,1,0.6,0.3,,,\n")
        self.assertEqual(len(data), 2000)
        self.assertEqual(float(data[-1]["ks"]), .9995)
        for row in data:
            x = float(row["ks"])
            self.assertAlmostEqual(float(row["A"]), math.exp(-((x-.5)/.25)**2) +
                                   2*math.exp(-((x-.75)/.125)**2), places=12)
        raw = self.raw
        self.out.unlink()
        self.invoke(self.normalized)
        self.assertEqual(raw, self.raw)

    def test_duplicate_series_zip_and_summary(self):
        z = self.root / "report.zip"
        with ZipFile(z, "w") as archive:
            archive.writestr("fit-summary.tsv", SUMMARY)
        data = self.invoke(SUMMARY, "--other", str(z))
        self.assertEqual(list(data[0]), ["ks", "average", "average (2)"])
        self.assertEqual(data[1000]["average (2)"], "1")

    def test_shadow_and_escape(self):
        self.invoke(HEADER + ROW.replace("A,", "<A>&,"), "--figure-title", "A & B", "--no-shadow")
        self.assertNotIn("fill-opacity", self.svg)
        self.assertIn("&lt;A&gt;&amp;", self.svg)
        self.assertIn("A &amp; B", self.svg)

    def test_named_indices(self):
        rows = self.invoke(",linestyle,color,linewidth,Unnamed: 4,Unnamed: 5,Unnamed: 6\n"
                           "ks,-,b,1,1,0.3,0.2")
        self.assertIn("ks (2)", rows[0])
        self.assertIn("fill-opacity", self.svg)

    def test_invalid_parameters(self):
        for raw in [HEADER, HEADER + ROW.replace("0.25", "0"), HEADER + ROW.replace("0.5", "nan"),
                    HEADER + ROW.replace("0.25", ""), HEADER + ROW.replace("#008080", "url(foo)"),
                    HEADER + ROW.replace("--", "invalid"), HEADER + ROW*25, SUMMARY.replace("ok", "unresolved_fit")]:
            with self.subTest(raw=raw[:80]), self.assertRaises(SystemExit):
                self.invoke(raw)
            self.assertFalse(self.out.exists())

    def test_conflicts(self):
        for args in [["--fit-bins", "50"], ["--peak-end", "51"], ["--figure-title", "x"*65],
                     ["--ks-peaks"], ["--fit-series", "total"], ["--peak-fit", "histogram", "--no-shadow"]]:
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.invoke(HEADER + ROW, *args)

    def test_bad_zip(self):
        z = self.root / "report.zip"
        with ZipFile(z, "w") as archive:
            archive.writestr("fit-summary.tsv", "x" * (2**21+1))
        with self.assertRaises(SystemExit):
            self.invoke(z)

    def components(self):
        with ZipFile(self.out) as z:
            rows = z.read("components.tsv").decode()
            return list(csv.DictReader(io.StringIO(rows), delimiter="\t"))

    def test_reopen_overlay(self):
        self.invoke(HEADER + ROW)
        original = self.out.rename(self.root / "first.zip")
        self.invoke(original)
        with ZipFile(original) as old, ZipFile(self.out) as new:
            self.assertEqual(old.namelist(), new.namelist())
            for name in old.namelist():
                self.assertEqual(old.read(name), new.read(name))

    def test_merge_overlays(self):
        self.invoke(HEADER + ROW)
        first = self.out.rename(self.root / "first.zip")
        self.invoke(first, "--other", str(first))
        self.assertEqual([x["series"] for x in self.components()], ["A", "A (2)"])

    def test_no_fallback_on_failed_summary(self):
        path = self.root / "bad.zip"
        with ZipFile(path, "w") as z:
            z.writestr("fit-summary.tsv", SUMMARY.replace("ok", "failed"))
            z.writestr("ksfit.csv", HEADER + ROW)
        with self.assertRaises(SystemExit):
            self.invoke(path)

    def test_component_areas(self):
        self.invoke(HEADER.rstrip() + ",,,\n" + ROW.rstrip() + ",3,0.5,0.25\n")
        a, b = self.components()
        expected = .25 * math.sqrt(math.pi) * math.erf(2)
        self.assertAlmostEqual(float(a["area"]), expected, places=13)
        self.assertAlmostEqual(float(b["series_area"]), 4 * expected, places=13)
        self.assertEqual(float(a["area_fraction"]), .25)
        self.assertEqual(float(b["area_fraction"]), .75)

    def test_zero_area(self):
        self.invoke(HEADER + "zero,b,-,1,0,0.25,2\n")
        row = self.components()[0]
        self.assertEqual(float(row["area"]), 0.)
        self.assertEqual(row["area_fraction"], "")

    def test_narrow_and_distant(self):
        self.invoke(HEADER + "narrow,r,-,1,1,0.50025,1e-8\ntail,b,-,1,1,-7,1\n")
        a, b = self.components()
        self.assertTrue(math.isclose(float(a["area"]), 1e-8 * math.sqrt(math.pi)))
        self.assertTrue(math.isclose(float(b["area"]), math.sqrt(math.pi) *
                                     (math.erfc(7) - math.erfc(8)) / 2))

    def test_html_labels(self):
        import json
        name = "</script><b>sample</b>"
        self.invoke(HEADER + ROW.replace("A,", name + ","), "--figure-title", name)
        with ZipFile(self.out) as z:
            html = z.read("index.html").decode()
        self.assertNotIn(name, html)
        payload = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
        self.assertEqual(payload[2], name)
        self.assertEqual(payload[-1][0][0], name)

    def test_oversized_overlay(self):
        path = self.root / "bad.zip"
        with ZipFile(path, "w") as z:
            z.writestr("ksfit.csv", HEADER + ROW + " " * 2**21)
        with self.assertRaises(SystemExit):
            self.invoke(path)

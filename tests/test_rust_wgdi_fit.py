"""Standalone WGDI peaksfit reports and option boundaries."""
import csv
import gzip
import io
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

from oggi import command_parser


class WgdiFit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "fit.zip"

    def invoke(self, text, *args, mode="gaussian"):
        source = self.root / "table.csv.gz"
        source.write_bytes(gzip.compress(text.encode()))
        parsed = command_parser("lens-compare").parse_args(
            ["--input", str(source), "--peak-fit", mode, *args, "-o", str(self.out)]
        )
        parsed.func(parsed)
        with ZipFile(self.out) as z:
            self.svg = ElementTree.fromstring(z.read("ks-fit.svg"))
            self.data = {name: list(csv.DictReader(io.StringIO(z.read(name).decode()), delimiter="\t"))
                         for name in z.namelist() if name.endswith(".tsv")}
        return self.data["fit-summary.tsv"][0]

    def test_symmetric(self):
        raw = "ks_median\n" + "".join(f"{1+i/100}\n" * round(80 * math.exp(-(i/9)**2)) for i in range(-24, 25))
        row = self.invoke(raw, "--peak-end", "2")
        self.assertEqual(row["status"], "ok")
        self.assertAlmostEqual(float(row["center"]), 1, places=6)
        self.assertGreater(float(row["correlation_squared"]), .99)
        curve = self.data["fit-curve.tsv"]
        self.assertEqual(len(curve), 200)
        for point in curve:
            self.assertAlmostEqual(float(point["gaussian"]), float(row["amplitude"]) * math.exp(
                -((float(point["ks"]) - float(row["center"])) / float(row["width"]))**2), places=10)

    def test_histogram_edges(self):
        row = self.invoke("ks\n_-1_0_0.25_0.5_0.75_1_1.1\n", "--fit-series", "total",
                          "--peak-end", "1", "--fit-bins", "4", mode="histogram")
        self.assertEqual((row["samples"], row["excluded"]), ("5", "2"))
        hist = self.data["histogram.tsv"]
        self.assertEqual([int(h["count"]) for h in hist], [1, 1, 1, 2])
        self.assertAlmostEqual(sum(float(h["density"]) * .25 for h in hist), 1)
        self.assertNotIn("fit-curve.tsv", self.data)

    def test_reported_means(self):
        row = self.invoke("ks_average,ks\n1,8_9\n2,9_10\n", "--fit-series", "average")
        self.assertEqual(row["samples"], "2")
        self.assertEqual(float(self.data["histogram.tsv"][0]["left"]), 1)

    def test_constant(self):
        row = self.invoke("ks_median\n0.2\n0.2\n")
        self.assertEqual(row["status"], "constant_or_single")
        self.assertEqual(row["center"], "")
        self.assertNotIn("fit-curve.tsv", self.data)

    def test_unresolved(self):
        row = self.invoke("ks_median\n0.01\n0.010001\n", "--fit-bins", "4")
        self.assertEqual(row["status"], "unresolved_fit")
        self.assertTrue(all(not r["gaussian"] for r in self.data["fit-curve.tsv"]))

    def test_invalid_data(self):
        for raw in ["ks\n1__2", "ks\nNaN", "ks\n_9_10", "ks,ks\n1,2", "other\n1"]:
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                self.invoke(raw, "--fit-series", "total")
            self.assertFalse(self.out.exists())

    def test_conflicts(self):
        for flags in [["--fit-bins","3"], ["--peak-start","3"], ["--ks-peaks"],
                      ["--other","other.lens"], ["--alignment","data.csv"], ["--max-ks","1"]]:
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.invoke("ks_median\n1", *flags)
        with self.assertRaises(SystemExit):
            self.invoke("ks_median\n1", "--fit-bins", "16", mode="off")
        self.out = self.root / "report.tsv"
        with self.assertRaises(SystemExit):
            self.invoke("ks_median\n1")

    def mixture(self, count):
        raw = "ks_median\n" + "".join(
            f"{j + .5 + i / 200}\n" * round(40 * math.exp(-(i / 8)**2))
            for j in range(count) for i in range(-22, 23)
        )
        return self.invoke(raw, "--fit-components", str(count),
                           "--peak-end", str(count), "--fit-bins", "320")

    def test_mixture_sum(self):
        row = self.mixture(3)
        self.assertEqual(row["status"], "ok")
        for j, suffix in enumerate(["", "_2", "_3"]):
            self.assertAlmostEqual(float(row["center"+suffix]), j+.5, places=5)
        parts = self.data["fit-components.tsv"]
        for i, point in enumerate(self.data["fit-curve.tsv"]):
            self.assertAlmostEqual(float(point["gaussian"]),
                                   sum(float(parts[j*320+i]["density"]) for j in range(3)), places=10)
        self.assertGreater(float(row["correlation_squared"]), .999)

    def test_six_components(self):
        row = self.mixture(6)
        self.assertEqual(row["status"], "ok")
        self.assertAlmostEqual(float(row["center_6"]), 5.5, places=4)
        self.assertEqual(len(self.data["fit-components.tsv"]), 1920)

    def test_mixture_figure(self):
        self.mixture(2)
        with ZipFile(self.out) as z:
            src = self.root / "ksfit.csv"
            src.write_bytes(z.read("ksfit.csv"))
            summary = self.root / "fit-summary.tsv"
            summary.write_bytes(z.read("fit-summary.tsv"))
        curves = []
        for i, path in enumerate([self.out, src, summary]):
            dest = self.root / f"plot{i}.zip"
            args = command_parser("lens-compare").parse_args(
                ["--input", str(path), "--peak-fit", "figure", "-o", str(dest)])
            args.func(args)
            with ZipFile(dest) as z:
                curves.append(z.read("curves.tsv"))
        self.assertEqual(curves[0], curves[1])
        self.assertEqual(curves[0], curves[2])

    def test_mixture_unresolved(self):
        raw = "ks_median\n" + "".join(
            f"{1+i/100}\n" * round(80 * math.exp(-(i/9)**2)) for i in range(-24, 25))
        row = self.invoke(raw, "--fit-components", "2")
        self.assertEqual(row["status"], "unresolved_fit")
        self.assertFalse(row["center_2"])
        with ZipFile(self.out) as z:
            self.assertNotIn("ksfit.csv", z.namelist())

    def test_component_guards(self):
        for mode, k, bins in [("gaussian", 0, 200), ("gaussian", 7, 200),
                              ("gaussian", 3, 23), ("histogram", 2, 200),
                              ("off", 2, 200), ("figure", 2, 200)]:
            with self.subTest(mode=mode, k=k), self.assertRaises(SystemExit):
                self.invoke("ks_median\n1\n", "--fit-components", str(k),
                            "--fit-bins", str(bins), mode=mode)
            self.assertFalse(self.out.exists())

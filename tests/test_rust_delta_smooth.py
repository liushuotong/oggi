import csv
import gzip
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

COUNTS = "CHROM\tPOS\tAD_REF.LOW\tAD_REF.HIGH\tAD_ALT.LOW\tAD_ALT.HIGH\tCI_95\n"
VALUES = "CHROM\tPOS\tdeltaSNP\n"


@unittest.skipUnless(executable(), "requires Rust")
class Smooth(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.src = Path(t.name) / "统计.tsv.gz"
        self.out = self.src.with_suffix(".zip")

    def call(self, data, opts=(), mode="smooth"):
        self.src.write_bytes(gzip.compress(data.encode()))
        args = command_parser("delta-view").parse_args(
            ["--input", str(self.src), "--mode", mode, "-o", str(self.out), *opts]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            for f in z.namelist():
                if f.endswith(".svg"):
                    ET.fromstring(z.read(f))
            return {
                f: list(csv.DictReader(z.read(f).decode().splitlines(), delimiter="\t"))
                for f in z.namelist()
                if f.endswith(".tsv")
            }

    def test_qtl_kernel(self):
        rows = self.call(
            VALUES + "B\t2\t-1\nA\t5\t-1\nA\t3\t0\nA\t1\t1\n", ["--window-bp", "4"]
        )["statistics.tsv"]
        w = (1 - 0.5**3) ** 3
        self.assertEqual([r["neighbors"] for r in rows], ["2", "3", "2", "1"])
        self.assertNotIn("G", rows[0])
        for r, x in zip(rows, [1 / (1 + w), 0, -1 / (1 + w), -1]):
            self.assertAlmostEqual(float(r["tricubeDeltaSNP"]), x)

    def test_qtl_counts(self):
        d = self.call(
            COUNTS + "<A>\t1\t10\t0\t0\t10\t0.3\n<A>\t2\t7\t7\t0\t0\t0.2\n",
            ["--counts", "--interval", "95", "--window-bp", "1"],
            "qtlseq",
        )
        a, b = d["statistics.tsv"]
        self.assertAlmostEqual(float(a["G"]), 40 * math.log(2))
        self.assertEqual((float(b["Gprime"]), float(a["deltaSNP"])), (0, 1))
        self.assertEqual(len(d["regions.tsv"]), 1)
        self.assertEqual([r["pass"] for r in d["points.tsv"]], ["true", "false"])

    def test_qtl_precision(self):
        d = self.call(
            "CHROM\tPOS\tdeltaSNP\tG\nA\t18446744073709551614\t0.25\t9\nA\t18446744073709551615\t0.75\t3\n",
            ["--window-bp", "2"],
        )
        self.assertAlmostEqual(
            float(d["statistics.tsv"][0]["Gprime"]),
            (9 + 3 * (7 / 8) ** 3) / (1 + (7 / 8) ** 3),
        )

    def test_qtl_default(self):
        d = self.call(VALUES + "A\t1\t-0.1\n")
        self.assertEqual(d["smoothing.tsv"][0]["radius_bp"], "2000000")
        self.assertNotIn("regions.tsv", d)

    def test_qtl_bad_values(self):
        for data, opts in [
            (COUNTS + "A\t1\t0\t1\t0\t3\t.1\n", ["--counts"]),
            (COUNTS + "A\t1\t2\t-1\t1\t1\t.1\n", ["--counts"]),
            (VALUES + "a\t0\t1\n", []),
            (VALUES + "a\t1\t1\na\t1\t0\n", []),
            (VALUES + "a\t3\tNaN\n", []),
            ("CHROM\tPOS\tdeltaSNP\tG\na\t1\t0\t-1\n", []),
        ]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.call(data, opts)
            self.assertFalse(self.out.exists())

    def test_qtl_bad_modes(self):
        for mode, opts in [
            ("qtlseq", ["--counts"]),
            ("gprime", ["--window-bp", "3"]),
            ("smooth", ["--window-bp", "-1"]),
            ("smooth", ["--interval", "95"]),
        ]:
            with self.subTest(mode=mode), self.assertRaises(SystemExit):
                self.call(VALUES + "a\t1\t1\n", opts, mode)
            self.assertFalse(self.out.exists())

    def test_qtl_grid(self):
        data = VALUES + "A\t1\t0\nA\t2\t1\nA\t5\t-0.4\n"
        result = self.call(data, ["--window-bp", "6", "--interpolate"])
        rows = result["statistics.tsv"]
        self.assertEqual(result["smoothing.tsv"][0]["evaluation"], "grid_cut_0.8")
        x, y, z = [float(r["tricubeDeltaSNP"]) for r in rows]
        self.assertAlmostEqual(y, 0.75 * x + 0.25 * z)
        self.assertNotAlmostEqual(y, float(rows[1]["pointwise_delta"]))

    def test_qtl_empty_grid(self):
        for data in ["A\t1\t0\n", "A\t1\t0\nA\t50\t1\n"]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.call(VALUES + data, ["--window-bp", "5", "--interpolate"])
            self.assertFalse(self.out.exists())

import csv
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "CHROM\tPOS\tdeltaSNP\tG\n"
DATA = "A\t1\t0.01\t1\nB\t1\t0\t1.2\nA\t2\t0.01\t1.5\nB\t2\t-0.01\t5\nA\t3\t0\t7\nB\t3\t0\t80\n"


@unittest.skipUnless(executable(), "requires Rust")
class Estimate(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "result.zip"

    def run_data(self, rows=DATA, flags=(), mode="estimate", header=HEADER):
        path = self.root / "数据.tsv"
        path.write_text(header + rows)
        args = command_parser("delta-view").parse_args(
            [
                "--input",
                str(path),
                "--mode",
                mode,
                "--window-bp",
                "1",
                "-o",
                str(self.out),
                *flags,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {
                k: list(csv.DictReader(z.read(k).decode().splitlines(), delimiter="\t"))
                for k in z.namelist()
                if k.endswith(".tsv")
            }

    def test_global_bh(self):
        data = self.run_data()
        m = data["model.tsv"][0]
        self.assertAlmostEqual(float(m["median"]), 3.25)
        self.assertAlmostEqual(float(m["mode"]), 1.1)
        rows = data["inference.tsv"]
        sigma = math.sqrt(math.log(3.25 / 1.1))
        p = [
            0.5
            * math.erfc(math.log(float(r["Gprime"]) / 3.25) / (sigma * math.sqrt(2)))
            for r in rows
        ]
        for r, x in zip(rows, p):
            expected = min(
                1, min(y * len(p) / sum(t <= y for t in p) for y in p if y >= x)
            )
            self.assertAlmostEqual(float(r["pvalue"]), x, places=13)
            self.assertAlmostEqual(float(r["qvalue"]), expected, places=13)
        self.assertEqual(len(data["regions.tsv"]), 1)

    def test_strict_filter(self):
        d = self.run_data(DATA + "B\t4\t-0.1\t0\nA\t4\t0.1\t2\n")
        rows = [x for x in d["inference.tsv"] if x["POS"] == "4"]
        self.assertEqual([x["background"] for x in rows], ["false", "false"])
        self.assertEqual(float(rows[1]["pvalue"]), 1.0)
        self.assertEqual(d["model.tsv"][0]["background"], "6")

    def test_hampel(self):
        rows = DATA + "B\t4\t0\t10000000000000\n"
        d = self.run_data(rows, ["--outlier-filter", "Hampel"])
        self.assertEqual(d["inference.tsv"][-1]["background"], "false")
        self.assertGreater(float(d["inference.tsv"][-1]["pvalue"]), 0)

    def test_ties(self):
        rows = "".join(
            f"A\t{i}\t0\t{v}\n" for i, v in enumerate([1, 2, 3, 4, 5, 6, 15, 16], 1)
        )
        m = self.run_data(rows)["model.tsv"][0]
        self.assertEqual(float(m["mode"]), 3.5)
        self.assertEqual(m["tied_steps"], "2")

    def test_degenerate(self):
        for rows, flags in [
            ("A\t1\t0.3\t2\nA\t2\t0.4\t3\n", []),
            ("A\t1\t0\t1\n", []),
            ("A\t1\t0\t1\nA\t2\t0\t1\nA\t3\t0\t1\n", []),
            (DATA + "A\t5\t0\t0\n", ["--outlier-filter", "Hampel"]),
        ]:
            with self.subTest(rows=rows), self.assertRaises(SystemExit):
                self.run_data(rows, flags)
            self.assertFalse(self.out.exists())

    def test_missing_g(self):
        with self.assertRaises(SystemExit):
            self.run_data("A\t1\t0\n", header="CHROM\tPOS\tdeltaSNP\n")

    def test_bad_filter(self):
        for mode, flags in [
            ("smooth", ["--outlier-filter", "Hampel"]),
            ("estimate", ["--filter-threshold", "0"]),
            ("estimate", ["--filter-threshold", "0.5"]),
            ("estimate", ["--outlier-filter", "Hampel", "--filter-threshold", "0.2"]),
        ]:
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.run_data(DATA, flags, mode)

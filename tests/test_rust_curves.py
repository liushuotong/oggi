"""Numerical and file contracts for existing standard-curve tables."""

import csv
import gzip
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "metric\tquantity\tct\n"
EXAMPLE = HEADER + "a\t1\t30\na\t10\t27\na\t100\t24\n"


@unittest.skipUnless(executable(), "requires Rust")
class Curves(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="统计 测试 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def invoke(self, data=EXAMPLE, mode="curve", reference=None):
        src = self.root / "data.tsv.gz"
        src.write_bytes(gzip.compress(data.encode()))
        output = self.root / "data.zip"
        argv = ["--input", str(src), "--mode", mode, "-o", str(output)]
        if reference is not None:
            argv += ["--reference", reference]
        args = command_parser("relative-expression").parse_args(argv)
        args.func(args)
        with ZipFile(output) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_exact(self):
        files = self.invoke()
        self.assertEqual(set(files), {"curves.tsv", "observations.tsv", "curves.svg"})
        row = next(csv.DictReader(files["curves.tsv"].splitlines(), delimiter="\t"))
        self.assertEqual(
            [float(row[k]) for k in ["slope", "intercept", "r_squared", "slope_se"]],
            [-3, 30, 1, 0],
        )
        self.assertAlmostEqual(
            float(row["efficiency_percent"]), 100 * (10 ** (1 / 3) - 1)
        )

    def test_logged(self):
        result = self.invoke(
            "ct\tlog10_quantity\tmetric\n31\t-1\tx\n27\t0\tx\n23\t1\tx\n", "log-curve"
        )
        self.assertIn("x\t3\t3\t-4\t27", result["curves.tsv"])

    def test_replicates(self):
        result = self.invoke(EXAMPLE + "a\t10\t26\na\t10\t28\n")
        row = next(csv.DictReader(result["curves.tsv"].splitlines(), delimiter="\t"))
        self.assertEqual((row["n"], row["levels"]), ("5", "3"))
        self.assertAlmostEqual(float(row["r_squared"]), 0.9)
        self.assertAlmostEqual(float(row["slope_se"]), math.sqrt(1 / 3))
        obs = list(
            csv.DictReader(result["observations.tsv"].splitlines(), delimiter="\t")
        )
        self.assertEqual([float(r["residual"]) for r in obs], [0, 0, 0, -1, 1])

    def test_multiple_metrics_and_escaping(self):
        result = self.invoke(EXAMPLE + EXAMPLE[len(HEADER) :].replace("a", "A<&>"))
        svg = ElementTree.fromstring(result["curves.svg"])
        self.assertEqual(len(svg.findall(".//{*}circle")), 6)
        self.assertEqual(len(svg.findall("./{*}g")), 2)
        self.assertIn("A<&>", "".join(svg.itertext()))

    def test_invalid(self):
        for data in [
            HEADER,
            EXAMPLE.replace("100", "10"),
            EXAMPLE.replace("100", "0"),
            EXAMPLE.replace("24", "nan"),
            EXAMPLE.replace("24", "-1"),
            EXAMPLE.replace("24", "40"),
            EXAMPLE.replace("metric", "ct"),
            EXAMPLE + "b\t1\t2\n",
            EXAMPLE.replace("30", "27").replace("24", "27"),
            EXAMPLE.replace("30", "27.0001").replace("24", "26.9999"),
        ]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.invoke(data)
            self.assertFalse((self.root / "data.zip").exists())

    def test_mode(self):
        for mode, ref in [("curve", "control"), ("relative", ""), ("log-curve", None)]:
            with self.assertRaises(SystemExit):
                self.invoke(mode=mode, reference=ref)

    def test_limit(self):
        with self.assertRaises(SystemExit):
            self.invoke(
                HEADER
                + "".join(
                    EXAMPLE[len(HEADER) :].replace("a", str(i)) for i in range(101)
                )
            )

"""Check the PCA exports against independently reconstructed sample values."""

import csv
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser


class PcaReport(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.out = self.root / "pca.zip"

    def run_report(self, rows, *flags):
        source = self.root / "input.tsv"
        source.write_text(rows, encoding="utf-8")
        args = command_parser("matrix-pca").parse_args(
            ["--input", str(source), "-o", str(self.out), *flags]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def test_original_exports_unchanged(self):
        files = self.run_report("id\tx\ty\na\t1\t1\nb\t2\t2\n")
        self.assertEqual(set(files), {"scores.tsv", "loadings.tsv", "variance.tsv"})

    def test_reconstruct_original_units(self):
        files = self.run_report(
            "id\t甲\t乙\nA<&\t2\t2\nB\t4\t6\nC\t6\t4\n", "--standardize", "--pca-report"
        )

        def rows(key):
            return list(csv.reader(files[key + ".tsv"].splitlines(), delimiter="\t"))[
                1:
            ]

        scale = rows("preprocessing")
        self.assertEqual([r[0] for r in scale], ["甲", "乙"])
        self.assertEqual([[float(x) for x in r[1:]] for r in scale], [[4, 2], [4, 2]])
        for sample, truth in zip(rows("scores"), [[2, 2], [4, 6], [6, 4]], strict=True):
            for col, vec in enumerate(rows("loadings")):
                z = sum(
                    float(x) * float(y)
                    for x, y in zip(sample[1:], vec[1:], strict=True)
                )
                self.assertAlmostEqual(
                    z * float(scale[col][2]) + float(scale[col][1]), truth[col]
                )
        plot = ET.fromstring(files["scores.svg"])
        self.assertEqual(len(plot.findall(".//{*}circle")), 3)
        self.assertIn("A<&", "".join(plot.itertext()))
        self.assertIn("75.0%", "".join(plot.itertext()))
        self.assertIn("25.0%", "".join(plot.itertext()))

    def test_rank_one_and_constant_axis(self):
        files = self.run_report("id\tx\ty\na\t1\t8\nb\t3\t8\n", "--pca-report")
        self.assertNotIn("NaN", files["scores.svg"])
        self.assertIn("100.0%", files["scores.svg"])
        row = files["preprocessing.tsv"].splitlines()[2].split("\t")
        self.assertEqual((row[0], float(row[1]), float(row[2])), ("y", 8.0, 1.0))
        for point in ET.fromstring(files["scores.svg"]).findall(".//{*}circle"):
            self.assertAlmostEqual(float(point.attrib["cy"]), 280.0)

    def test_reject_repeated_decimal(self):
        with self.assertRaisesRegex(SystemExit, "constant column"):
            self.run_report(
                "id\tx\ty\na\t1\t0.1\nb\t3\t0.1\nc\t5\t0.1\n", "--standardize"
            )
        self.assertFalse(self.out.exists())

import csv
import gzip
import random
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class PlantWindows(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / "out.zip"
        self.unit = "".join(random.Random(101).choices("ACGT", k=153))

    def run_scan(self, data, *opts, sliding=True):
        src = self.base / "plant.fa.gz"
        src.write_bytes(gzip.compress(data.encode()))
        args = command_parser("plant-landmarks").parse_args(
            [
                "--input",
                str(src),
                "-o",
                str(self.out),
                *(["--sliding"] if sliding else []),
                *opts,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            files = {key: z.read(key).decode() for key in z.namelist()}
        self.out.unlink()
        for name, text in files.items():
            if name.endswith(".svg"):
                ET.fromstring(text)
        return files

    def rows(self, data, key):
        return list(csv.DictReader(data[key + ".tsv"].splitlines(), delimiter="\t"))

    def test_overlap(self):
        data = self.run_scan(">a&b\n" + (self.unit * 700)[:101876])
        rows = self.rows(data, "windows")
        self.assertEqual(len(rows), 97)
        self.assertTrue(
            all(
                w["mode_bp"] == "153"
                and w["pass"] == "true"
                and w["matches"] == w["comparisons"]
                for w in rows
            )
        )
        (a,) = self.rows(data, "candidates")
        self.assertEqual(
            (a["start0"], a["end0"], a["length_bp"]), ("0", "101000", "101000")
        )
        self.assertEqual(self.rows(data, "review")[0]["candidate_union_bp"], "101000")
        self.assertIn("a&amp;b", data["density.svg"])

    def test_gaps_and_short(self):
        data = self.run_scan(
            ">x\n" + "N" * 5100 + "Rnn\n>y\n" + "CCCTAAA" * 8 + "TTTAGGG" * 8, "--ends"
        )
        x, y = self.rows(data, "review")
        self.assertEqual(
            [x[k] for k in ("n_runs", "n_bp", "longest_n_run", "terminal_pattern")],
            ["2", "5102", "5100", "neither"],
        )
        self.assertEqual((y["windows"], y["terminal_pattern"]), ("0", "both"))
        self.assertEqual(self.rows(data, "windows")[0]["mode_bp"], "")
        self.assertIn("No complete window", data["density.svg"])

    def test_settings(self):
        src = ">x\n" + self.unit * 110
        data = self.run_scan(
            src,
            "--scan-window",
            "3000",
            "--scan-step",
            "1500",
            "--min-period",
            "153",
            "--max-period",
            "153",
            "--min-array",
            "16500",
        )
        self.assertEqual(len(self.rows(data, "windows")), 10)
        self.assertEqual(self.rows(data, "candidates")[0]["length_bp"], "16500")
        for opts in [
            ("--min-period", "154"),
            ("--max-period", "152"),
            ("--min-array", "16501"),
        ]:
            self.assertFalse(self.rows(self.run_scan(src, *opts), "candidates"))

    def test_legacy_terminal_parity(self):
        seq = (
            ">a\n"
            + "CCCTAAA" * 6
            + self.unit * 210
            + "TTTAGGG" * 8
            + "\n>b\n"
            + "N" * 6000
        )
        old = self.run_scan(seq, "--ends", sliding=False)
        new = self.run_scan(seq, "--ends", "--scan-step", "300")
        self.assertEqual(old["ends.tsv"], new["ends.tsv"])
        self.assertNotIn("windows.tsv", old)
        self.assertEqual(self.rows(new, "review")[0]["terminal_pattern"], "both")

    def test_bad_settings(self):
        for k, x in [
            ("scan-step", 99),
            ("scan-step", 6000),
            ("min-period", 201),
            ("max-period", 1001),
            ("min-array", 4999),
            ("scan-window", 900),
        ]:
            with self.assertRaises(SystemExit):
                self.run_scan(">x\nACGT", "--" + k, str(x))
            self.assertFalse(self.out.exists())
        with self.assertRaises(SystemExit):
            self.run_scan(">x\nACGT", "--min-period", "90", sliding=False)

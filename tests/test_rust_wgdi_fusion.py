"""WGDI 0.75 shared-boundary and breakpoint table modes."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile
from oggi import command_parser

FILES = {
    "left.tsv": "A\t1\t10\tred\t1\nA\t10\t40\tblue\t2\n",
    "top.tsv": "B\t1\t20\tblue\t1\nB\t20\t40\tred\t2\n",
    "a.lens": "X\t100\t20\nA\t200\t40\n",
    "b.lens": "B\t300\t40\nY\t100\t20\n",
    "blocks.csv": """id,chr1,chr2,start1,end1,start2,end2,density2,block2
1,A,B,3,17,29,10,0.3,10_12_20_21_29
2,A,B,5,10,13,24,0.5,13_16_21_24
3,A,B,18,27,11,31,0.7,11_14_21_31
4,A,B,8,18,18,26,0.1,18_19_21_26
5,A,Y,4,20,8,13,0.9,8_13
6,A,B,1,8,2,23,0.8,2_20_23
""",
}


class Fusion(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name, text in FILES.items():
            (self.root / name).write_text(text)
        self.out = self.root / "out.zip"

    def run_mode(self, mode, *options):
        self.out.unlink(missing_ok=True)
        flags = ["--input", str(self.root / "blocks.csv")]
        if mode == "shared":
            flags = ["--input", str(self.root / "a.lens"), "--other", str(self.root / "b.lens"),
                     "--blocks", str(self.root / "blocks.csv"), "--ancestor-left", str(self.root / "left.tsv")]
        args = command_parser("lens-compare").parse_args([
            *flags, "--ancestor-top", str(self.root / "top.tsv"), "--fusion-mode", mode,
            *options, "-o", str(self.out)])
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode().splitlines() for k in z.namelist()}

    def test_shared(self):
        data = self.run_mode("shared", "--fusion-length", "4")
        row, = csv.DictReader(data["filtered.csv"])
        self.assertEqual((row["id"], row["break_length1"], row["break_length2"]), ("1", "8", "10"))
        self.assertEqual(data["left.lens"], ["A\t200\t40"])
        self.assertEqual(data["top.lens"], ["B\t300\t40"])
        self.assertIn("unknown_chromosome", data["audit.tsv"][5])

    def test_endpoint_contact(self):
        data = self.run_mode("shared", "--fusion-length", "1")
        rows = list(csv.DictReader(data["filtered.csv"]))
        self.assertEqual([r["id"] for r in rows], ["1","2","4"])
        self.assertEqual(rows[1]["break_length1"], "1")

    def test_counts(self):
        data = self.run_mode("counts", "--fusion-side", "2")
        self.assertEqual(data["counts.tsv"][1], "B\t20\t3\t2")
        self.assertEqual(data["audit.tsv"][1], "1\tkept\t20\t2\t1\t2")
        self.assertIn("low_density", data["audit.tsv"][4])
        self.assertIn("short_side", data["audit.tsv"][6])

    def test_empty(self):
        for mode in ("shared","counts"):
            data = self.run_mode(mode)
            self.assertEqual(len(data["filtered.csv"]), 1)
            self.assertEqual(len(data["audit.tsv"]), 7)

    def test_three_columns(self):
        (self.root / "top.tsv").write_text("B\t1\t20\nB\t20\t50\n")
        data = self.run_mode("counts", "--fusion-side", "2", "--fusion-density", "0.5")
        self.assertEqual(data["counts.tsv"][1], "B\t20\t2\t2")

    def test_invalid_options(self):
        for mode, opts in [("counts", ["--fusion-side", "0"]), ("counts", ["--fusion-density", "nan"]),
                           ("counts", ["--fusion-length", "5"]), ("shared", ["--fusion-side", "3"]),
                           ("shared", ["--classify-blocks"]), ("off", ["--fusion-length", "1"])]:
            with self.assertRaises(SystemExit):
                self.run_mode(mode, *opts)
            self.assertFalse(self.out.exists())

    def test_bad_csv(self):
        for old, new in [("block2", "chr1"), ("0.3", "NaN"), ("10_12", "10__12"), ("density2", "d")]:
            (self.root / "blocks.csv").write_text(FILES["blocks.csv"].replace(old, new))
            with self.assertRaises(SystemExit):
                self.run_mode("counts")
            self.assertFalse(self.out.exists())

    def test_bad_lens(self):
        (self.root / "a.lens").write_text(FILES["a.lens"]*2)
        with self.assertRaises(SystemExit):
            self.run_mode("shared")

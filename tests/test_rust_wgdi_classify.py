"""Existing WGDI blockinfo classification and traceability."""
import csv
import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from oggi import command_parser

LEFT = "A\t0\t5\tred\t1\nA\t10\t5\tblue\t2\n"
TOP = "B\t0\t4\tred\t1\nB\t4\t12\tred\t2\n"
TABLE = """id,chr1,chr2,start1,end1,start2,end2,class1,class2,note
1,A,B,0,10,0,6,8,8,"a,b"
2,A,B,9,5,10,5,8,8,x
3,A,B,0,5,4,12,8,8,y
4,C,B,2,3,4,5,8,8,z
5,A,B,10,14,12,15,8,8,n
"""


class Classification(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "out.zip"
        self.left = self.root / "left.tsv"
        self.top = self.root / "top.tsv"
        self.source = self.root / "blocks.csv.gz"
        self.left.write_text(LEFT)
        self.top.write_text(TOP)
        self.source.write_bytes(gzip.compress(TABLE.encode()))

    def run_tool(self, *opts, mode=True):
        self.output.unlink(missing_ok=True)
        args = command_parser("lens-compare").parse_args([
            "--input", str(self.source), "-o", str(self.output),
            *(["--classify-blocks", "--ancestor-left", str(self.left),
               "--ancestor-top", str(self.top)] if mode else []), *opts])
        args.func(args)
        with ZipFile(self.output) as z:
            return {name: list(csv.DictReader(z.read(name).decode().splitlines(),
                          delimiter="," if name.endswith(".csv") else "\t")) for name in z.namelist()}

    def test_labels(self):
        result = self.run_tool()
        rows = result["classified.csv"]
        self.assertEqual([r["id"] for r in rows], ["1", "2", "3", "5"])
        self.assertEqual([r["class1"] for r in rows], ["1", "2", "1", "0"])
        self.assertEqual(rows[0]["note"], "a,b")
        self.assertAlmostEqual(float(rows[0]["diff"]), 4/6)
        self.assertEqual(rows[1]["class1_color"], "blue")

    def test_tie_and_missing(self):
        rows = self.run_tool()["classification.tsv"]
        self.assertEqual((rows[0]["left_line"], rows[0]["left_ties"]), ("1", "2"))
        self.assertEqual(rows[3]["status"], "unknown_chromosome")
        self.assertEqual(rows[4]["status"], "kept_unassigned")
        self.assertEqual(rows[4]["left_overlap"], "0")

    def test_filters(self):
        color, label = "--same-protochromosome", "--same-subgenome"
        for flags, ids in [([color], "135"), ([label], "125"), ([color, label], "15")]:
            self.assertEqual("".join(r["id"] for r in self.run_tool(*flags)["classified.csv"]), ids)

    def test_custom(self):
        r = self.run_tool("--class-columns", "L,R")["classified.csv"][0]
        self.assertEqual((r["class1"], r["L"], r["R_color"]), ("8", "1", "red"))

    def test_columns(self):
        for names in ("one", "L,L", "a,a_color", "id,b", "diff,c", ",b"):
            with self.assertRaises(SystemExit):
                self.run_tool("--class-columns", names)
            self.assertFalse(self.output.exists())

    def test_options(self):
        for option in ("--same-subgenome", "--same-protochromosome", "--classify-blocks"):
            with self.assertRaises(SystemExit):
                self.run_tool(option, mode=False)
        with self.assertRaises(SystemExit):
            self.run_tool("--karyotype")

    def test_bad_tables(self):
        for data in (TABLE.replace("chr1", "chr2"), TABLE.replace("0,10", "0,0"),
                     TABLE.replace("start2", "bad"), TABLE.splitlines()[0]):
            self.source.write_bytes(gzip.compress(data.encode()))
            with self.assertRaises(SystemExit):
                self.run_tool()
            self.assertFalse(self.output.exists())

    def test_bad_tracks(self):
        for track in ("", "A\t2\t2\tblue\t1", "A\t3\t4\tred", "A\t0\t2\tred\tna"):
            self.left.write_text(track)
            with self.assertRaises(SystemExit):
                self.run_tool()

"""Counts from archived annotation tables, without sequence input."""
import csv
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import test_rust_report_batch as batch
from test_rust_ipr_catalog import scan, json_report
from oggi import command_parser


@unittest.skipUnless(batch.executable(), "requires Rust")
class Matrix(unittest.TestCase):
    call = batch.ReportBatch.call

    def matrix(self, items, view="all"):
        self.out = self.call(items, view, ("--entry-matrix",))
        reader = csv.reader(io.StringIO(self.out["entry-matrix.tsv"]), delimiter="\t")
        self.header = next(reader)
        return {tuple(row[:3]): [int(x) for x in row[3:]] for row in reader}

    def test_independent_ids(self):
        rows = self.matrix({"b.tsv": scan(), "a.tsv": scan() + scan("B")})
        self.assertEqual(self.header[-2:], ["R0001", "R0002"])
        self.assertEqual(rows["source", "smart", "SM1"], [2, 3, 2, 1])
        self.assertIn("R0002\tA\tsmart", self.out["all-matches.tsv"])

    def test_duplicate_location(self):
        rows = self.matrix({"x.tsv": scan() + scan(start=3)})
        self.assertEqual(rows["source", "smart", "SM1"], [1, 1, 1])
        self.assertEqual(len(self.out["all-matches.tsv"].splitlines()), 3)

    def test_cross_source(self):
        rows = self.matrix({"x.tsv": scan() + scan(db="Pfam")})
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows["linked", "interpro", "IPR000001"], [1, 1, 1])

    def test_fragmented(self):
        rows = self.matrix({"x.json": json.dumps(json_report())})
        self.assertEqual(rows["source", "smart", "SM1"][1], 4)

    def test_no_link(self):
        rows = self.matrix({"x.tsv": scan(ipr="-")})
        self.assertEqual(list(rows), [("source", "smart", "SM1")])

    def test_smart_filter(self):
        rows = self.matrix({"a.tsv": scan(), "b.tsv": scan(db="Pfam")}, "smart")
        self.assertEqual(rows["source", "smart", "SM1"], [1, 1, 1, 0])

    def test_empty(self):
        self.assertEqual(self.matrix({"a.tsv": scan(ipr="-")}, "ipr"), {})
        self.assertIn("matrix.html", self.out["index.html"])
        self.assertEqual(len(self.out["all-matches.tsv"].splitlines()), 1)

    def test_legacy(self):
        out = self.call({"x.tsv": scan()})
        self.assertNotIn("entry-matrix.tsv", out)
        self.assertNotIn("matrix.html", out["index.html"])

    def test_requires_batch(self):
        with TemporaryDirectory() as root:
            src = Path(root) / "x.tsv"
            src.write_text(scan())
            args = command_parser("interpro-table").parse_args([
                "--input", str(src), "--architecture", "--entry-matrix",
                "-o", str(src.with_suffix(".zip")),
            ])
            with self.assertRaises(SystemExit):
                args.func(args)

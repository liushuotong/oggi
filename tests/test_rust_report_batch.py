"""Independent local reports must keep their original namespaces."""

import gzip
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from test_rust_ipr_catalog import json_report, scan

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class ReportBatch(unittest.TestCase):
    def call(self, items, view="smart", flags=(), arch=True):
        with TemporaryDirectory() as d:
            src = Path(d) / "reports.zip"
            out = Path(d) / "out.zip"
            with ZipFile(src, "w") as z:
                for name, data in items.items():
                    z.writestr(name, data)
            opts = ["--architecture"] if arch else []
            args = command_parser("interpro-table").parse_args(
                [
                    "--input",
                    str(src),
                    "--report-batch",
                    "--evidence",
                    view,
                    *opts,
                    *flags,
                    "-o",
                    str(out),
                ]
            )
            args.func(args)
            with ZipFile(out) as z:
                return {n: z.read(n).decode() for n in z.namelist()}

    def test_namespaces(self):
        z = self.call({"b/r.tsv": scan(start=3), "a/r.tsv": scan()})
        self.assertIn("R0001\ta/r.tsv\tsmart\t1\t1", z["reports.tsv"])
        self.assertIn("R0002\tA\tsmart\tmatched\t20\t8", z["all-coverage.tsv"])
        self.assertEqual(len(z["all-summary.tsv"].splitlines()), 3)

    def test_mixed(self):
        z = self.call(
            {
                "a.tsv.gz": gzip.compress(scan().encode()),
                "b.json.gz": gzip.compress(json.dumps(json_report()).encode()),
            }
        )
        self.assertIn("R0002/architecture.html", z)
        self.assertIn("R0001/selection.tsv", z)

    def test_absent(self):
        z = self.call({"x.tsv": scan(db="Pfam")})
        self.assertIn("source_absent", z["all-selection.tsv"])
        self.assertIn("smart\t1\t0\t0\t0\t0", z["reports.tsv"])

    def test_ipr(self):
        z = self.call({"x.tsv": scan() + scan(db="Pfam", sig="P2", start=4)}, "ipr")
        self.assertIn("R0001\tA\tIPR000001\t2\t2\t2\t10", z["all-ipr-coverage.tsv"])

    def test_all(self):
        z = self.call({"x.tsv": scan() + scan(db="Pfam", sig="P2")}, "all")
        self.assertNotIn("all-selection.tsv", z)
        self.assertIn("all\t1\t1\t2", z["reports.tsv"])

    def test_escape(self):
        z = self.call({"<img>.tsv": scan()})
        self.assertNotIn("<img>", z["index.html"])
        self.assertIn("<img>", z["reports.tsv"])

    def test_bad_member(self):
        for bad in ["../x.tsv", "a.txt", "a.zip", "/a.tsv"]:
            with self.assertRaises(SystemExit):
                self.call({bad: scan()})

    def test_corrupt(self):
        for bad in ["x.json", "x.tsv", "x.tsv.gz"]:
            with self.assertRaises(SystemExit):
                self.call({"a.tsv": scan(), bad: "invalid"})

    def test_limits(self):
        with self.assertRaises(SystemExit):
            self.call({f"{i}.tsv": scan() for i in range(129)})

    def test_mode(self):
        with self.assertRaises(SystemExit):
            self.call({"a.tsv": scan()}, "all", arch=False)

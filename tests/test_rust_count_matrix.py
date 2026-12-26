"""Weighted similarity from archived numeric tables."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser

DATA = "Orthogroup\tC\tA\tB\tTotal\nx\t0\t4\t1\t5\ny\t0\t1\t4\t5\nz\t2\t0\t0\t2\n"


class CountMatrix(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "counts.tsv"
        self.source.write_text(DATA)
        self.index = 0

    def export(self, *flags, src=None, cluster=True):
        self.index += 1
        self.dest = self.root / (str(self.index) + (".zip" if cluster else ".tsv"))
        args = command_parser("set-similarity").parse_args([
            "--input", str(src or self.source), "--copy-counts",
            *(["--cluster-sets"] if cluster else []), *flags, "-o", str(self.dest)
        ])
        args.func(args)
        if not cluster:
            return self.dest.read_text()
        with ZipFile(self.dest) as z:
            return {name: z.read(name).decode() for name in z.namelist()}

    def test_weights(self):
        report = self.export()
        self.assertEqual(report["pairs.tsv"], self.export(cluster=False))
        self.assertIn("A\tB\t2\t2\t2\t8\t0.25\n", report["pairs.tsv"])
        disjoint = report["pairs.tsv"].splitlines()[2].split("\t")
        self.assertEqual(disjoint[:-1], ["A", "C", "0", "3", "0", "7"])
        self.assertEqual(float(disjoint[-1]), 0)
        self.assertIn("4\t1\t2\t0.750000000000", report["merges.tsv"])
        self.assertIn("加权 Jaccard", report["index.html"])

    def test_round_trip_and_subset(self):
        report = self.export()
        archive = self.dest
        self.assertEqual(report, self.export(src=archive))
        keep = self.root / "keep.txt"
        keep.write_text("B\nA\n")
        sub = self.export("--project-groups", str(keep), src=archive)
        self.assertEqual(sub["copy-counts.tsv"], "item\tA\tB\nx\t4\t1\ny\t1\t4\n")
        self.assertEqual(sub, self.export(src=self.dest))

    def test_large_sum(self):
        self.source.write_text("item\tA\tB\nx\t4294967295\t1\ny\t1\t4294967295\n")
        self.assertIn("\t2\t8589934590\t", self.export(cluster=False))

    def test_html(self):
        self.source.write_text("item\tA\t中\n</script>\t1\t2\n__proto__\t3\t4\n")
        html = self.export()["index.html"]
        self.assertEqual(html.count("</script>"), 1)
        self.assertIn("JSON.parse(", html)

    def test_invalid(self):
        for data in [DATA.replace("5\n", "6\n"), DATA.replace("x\t", "y\t"),
                     DATA.replace("C\t", "A\t"), DATA.replace("4", "-1"),
                     "item\tA\tB\nx\t0\t2\n", "item\tA\tB\nx\t2\t2\ny\t0\t0\n",
                     "item\tA\tB\nx\t2\t3.5\n", "item\tA\tB\nx\t2\t4294967296\n"]:
            self.source.write_text(data)
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.export()
            self.assertFalse(self.dest.exists())

    def test_conflicts(self):
        for flag in ["--assemblies", "--comparisons"]:
            with self.assertRaises(SystemExit):
                self.export(flag, cluster=False)

    def test_missing_counts(self):
        z = self.root / "empty.zip"
        with ZipFile(z, "w") as f:
            f.writestr("members.tsv", DATA)
        with self.assertRaises(SystemExit):
            self.export(src=z)

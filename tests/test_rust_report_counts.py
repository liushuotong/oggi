"""Cross-report counts from archived tables. Never infer unavailable observations."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
import test_rust_family_collection as collection
from test_rust_ipr_catalog import scan


class ReportCounts(unittest.TestCase):
    call = collection.Collection.call
    use = collection.Collection.use

    def compare(self, files, tool="set-similarity"):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "archive.zip"
            with ZipFile(src, "w") as z:
                for name, value in files.items():
                    z.writestr(name, value)
            dest = root / ("comparison.tsv" if tool == "set-similarity" else "plot.zip")
            opts = command_parser(tool).parse_args(["--input", str(src), "--copy-counts", "-o", str(dest)])
            opts.func(opts)
            if dest.suffix == ".tsv":
                return dest.read_text()
            with ZipFile(dest) as z:
                return z.read("intersections.tsv").decode()

    def test_duplicate_fragments_and_repeated_names(self):
        result = self.use(self.call({"a.tsv": scan() + scan(start=3) + scan("B"), "b.tsv": scan()}))
        self.assertEqual(result["report-counts.tsv"], "item\tR0001\tR0002\nIPR000001\t2\t1\n")
        self.assertIn("R0001\t2\t2\t0\t2\tcomplete", result["report-coverage.tsv"])
        self.assertIn("R0001\tR0002\t1\t1\t1\t2\t0.5", self.compare(result))
        self.assertIn("1\t1\t1", self.compare(result, "set-overlap"))

    def test_missing_is_not_zero(self):
        for source, state in [(scan(db="Pfam"), "unavailable"),
                              (scan(db="Pfam")+scan("B"), "partial")]:
            result = self.use(self.call({"a.tsv": scan(), "b.tsv": source}))
            self.assertIn("IPR000001\t1\tNA", result["report-counts.tsv"])
            self.assertIn(state, result["report-coverage.tsv"])
            for tool in ("set-similarity", "set-overlap"):
                with self.assertRaisesRegex(SystemExit, "Incomplete report counts"):
                    self.compare(result, tool)

    def test_known_zero(self):
        result = self.use(self.call({"a.tsv": scan(), "b.tsv": scan(ipr="IPR000002")}))
        self.assertIn("IPR000001\t1\t0", result["report-counts.tsv"])
        self.assertIn("R0002\t1\t1\t0\t0\tempty", result["report-coverage.tsv"])
        with self.assertRaisesRegex(SystemExit, "positive count"):
            self.compare(result)

    def test_ambiguous_sources(self):
        with self.assertRaisesRegex(SystemExit, "Ambiguous count archive"):
            self.compare({"report-counts.tsv": "item\tA\tB\nx\t1\t1\n", "copy-counts.tsv": "item\tA\tB\nx\t2\t1\n"})

    def test_gene_map_does_not_collapse_records(self):
        result = self.use(self.call({"a.tsv": scan() + scan("B"), "b.tsv": scan()}),
                          mapping="report\toriginal_id\tgene\nR0001\tA\tG\nR0001\tB\tG\nR0002\tA\tG\n", scoped=True)
        self.assertIn("IPR000001\t2\t1", result["report-counts.tsv"])
        self.assertIn("0.5", self.compare(result))

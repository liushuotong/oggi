"""Reuse independent archived annotation reports without conflating identifiers."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
import test_rust_report_batch as batch
from test_rust_ipr_catalog import HEADER, FAMILY, DOMAIN, scan, json_report


@unittest.skipUnless(batch.executable(), "requires Rust")
class Collection(unittest.TestCase):
    call = batch.ReportBatch.call

    def use(self, tables, catalog=True, mapping=None, scoped=False):
        with TemporaryDirectory() as d:
            root = Path(d)
            src, out = root / "batch.zip", root / "result.zip"
            with ZipFile(src, "w") as z:
                for name, text in tables.items():
                    z.writestr(name, text)
            opts = ["--input", str(src), "--matrix", "-o", str(out)]
            if scoped:
                opts.remove("--matrix")
                opts.append("--report-genes")
            if catalog:
                (root / "entry.list").write_text(HEADER + FAMILY + DOMAIN)
                opts.extend(["--entry-list", str(root / "entry.list")])
            if mapping:
                (root / "mapping.tsv").write_text(mapping)
                opts.extend(["--gene-map", str(root / "mapping.tsv")])
            args = command_parser("family-members").parse_args(opts)
            args.func(args)
            with ZipFile(out) as z:
                return {p: z.read(p).decode() for p in z.namelist()}

    def test_namespaces(self):
        out = self.use(self.call({"a.tsv": scan(), "b.tsv": scan()}, "all"))
        self.assertIn("R0001:A\tR0001\tA", out["report-ids.tsv"])
        self.assertIn("R0002:A\t1", out["protein-matrix.tsv"])
        self.assertIn("Example one\t2\t\t2", out["families.tsv"])

    def test_mapping(self):
        out = self.use(self.call({"a.tsv": scan(), "b.tsv": scan()}),
                       mapping="id\tgene\nR0001:A\tg1\nR0002:A\tg2\n")
        self.assertIn("g2\t1", out["gene-matrix.tsv"])

    def test_missing(self):
        out = self.use(self.call({"a.tsv": scan(), "b.tsv": scan(db="Pfam")}))
        self.assertIn("R0002:A\tNA", out["protein-matrix.tsv"])
        self.assertIn("R0002:A\tsmart\tsource_absent", out["source-selection.tsv"])

    def test_unlinked(self):
        out = self.use(self.call({"a.tsv": scan(), "b.tsv": scan(ipr="-")}, "ipr"))
        self.assertIn("R0002:A\t\tno_explicit_link", out["proteins.tsv"])

    def test_typed(self):
        out = self.use(self.call({"a.json": json.dumps(json_report())}, "all"), False)
        self.assertIn("R0001:B\t0", out["protein-matrix.tsv"])
        self.assertIn("R0001:A\t1", out["protein-matrix.tsv"])

    def test_missing_metadata(self):
        with self.assertRaises(SystemExit):
            self.use(self.call({"a.tsv": scan()}, "all"), False)

    def test_tamper(self):
        tables = self.call({"a.tsv": scan()})
        for key in ("reports.tsv", "R0001/summary.tsv", "R0001/selection.tsv", "R0001/matches.tsv"):
            with self.assertRaises(SystemExit):
                self.use({**tables, key: tables[key].splitlines(True)[0]})

    def test_bad_totals(self):
        tables = self.call({"a.tsv": scan()})
        tables["reports.tsv"] = tables["reports.tsv"].replace("smart\t1", "smart\t2")
        with self.assertRaises(SystemExit):
            self.use(tables)

    def test_extra_inputs(self):
        tables = self.call({"a.tsv": scan()})
        for name in ("R0002/summary.tsv", "../x", "matches.tsv"):
            with self.assertRaises(SystemExit):
                self.use({**tables, name: "unexpected"})

    def test_untrusted_aggregate(self):
        tables = self.call({"a.tsv": scan()}, "all", ("--entry-matrix",))
        expected = self.use(tables)
        tables.update({"entry-matrix.tsv": "bad", "all-matches.tsv": "bad", "index.html": "bad"})
        self.assertEqual(self.use(tables), expected)

    def test_separate_same_gene(self):
        batch_data = self.call({"a.tsv": scan(), "b.tsv": scan()})
        out = self.use(batch_data, mapping="report\toriginal_id\tgene\nR0001\tA\tg\nR0002\tA\tg\n", scoped=True)
        self.assertEqual(out["gene-matrix.tsv"].splitlines()[1:], ["R0001:g\t1", "R0002:g\t1"])
        self.assertIn("Example one\t2\t2\t2", out["families.tsv"])
        self.assertIn("R0002:A\tR0002\tA\tR0002:g\tg", out["gene-ids.tsv"])
        legacy = self.use(batch_data, mapping="id\tgene\nR0001:A\tg\nR0002:A\tg\n")
        self.assertEqual(legacy["gene-matrix.tsv"].splitlines()[1:], ["g\t2"])
        self.assertNotIn("gene-coverage.tsv", legacy)

    def test_group_coverage(self):
        data = self.call({"x.tsv": scan() + scan(name="B", db="Pfam"), "y.tsv": scan(db="Pfam")})
        out = self.use(data, mapping="report\toriginal_id\tgene\nR0001\tA\tg\nR0001\tB\tg\nR0002\tA\tg\n", scoped=True)
        self.assertIn("R0001:g\t2\t1\t1\tpartial", out["gene-coverage.tsv"])
        self.assertIn("R0002:g\t1\t0\t1\tunavailable", out["gene-coverage.tsv"])
        self.assertEqual(out["gene-matrix.tsv"].splitlines()[1:], ["R0001:g\t1", "R0002:g\tNA"])

    def test_alias_in_report(self):
        data = self.call({"x.tsv": scan() + scan(name="B")})
        out = self.use(data, mapping="gene\toriginal_id\treport\ng\tB\tR0001\ng\tA\tR0001\n", scoped=True)
        self.assertIn("R0001:g\t2\t2\t0\tcomplete", out["gene-coverage.tsv"])
        self.assertIn("R0001:g\t2", out["gene-matrix.tsv"])

    def test_embedded_colon(self):
        data = self.call({"x.tsv": scan(name="X:Y")})
        out = self.use(data, mapping="id\treport\toriginal_id\tgene\nR0001:X:Y\tR0001\tX:Y\tG:H\n", scoped=True)
        self.assertIn("R0001:X:Y\tR0001\tX:Y\tR0001:G:H\tG:H", out["gene-ids.tsv"])

    def test_invalid_scopes(self):
        data = self.call({"x.tsv": scan()})
        for value in ("R0001\tA\t", "R0002\tA\tg", "R1\tA\tg", "R0001\tB\tg",
                      "R0001\tA\tg\nR0001\tA\tg", "R0001:x\tA\tg", "R0001\tA\tg\nR0001\tB\tg"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                self.use(data, mapping="report\toriginal_id\tgene\n"+value+"\n", scoped=True)

    def test_conflicting_id(self):
        with self.assertRaises(SystemExit):
            self.use(self.call({"x.tsv":scan()}), mapping="id\treport\toriginal_id\tgene\nR0002:A\tR0001\tA\tg\n",scoped=True)

    def test_requires_mapping(self):
        with self.assertRaises(SystemExit):
            self.use(self.call({"x.tsv":scan()}),scoped=True)

    def test_plain_table_cannot_fake_report(self):
        with TemporaryDirectory() as d:
            root = Path(d)
            (root/"table.tsv").write_text("id\tentry\ttype\tname\nR0001:A\tIPR000001\tfamily\ta\n")
            (root/"map.tsv").write_text("report\toriginal_id\tgene\nR0001\tA\tg\n")
            args = command_parser("family-members").parse_args(["--input",str(root/"table.tsv"),"--gene-map",str(root/"map.tsv"),"--report-genes","-o",str(root/"out.zip")])
            with self.assertRaises(SystemExit):
                args.func(args)

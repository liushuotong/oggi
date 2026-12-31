import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import oggi
from oggi.family import identification as family
from oggi.family.reference_support import summarize
from oggi.plugins.paper_tables import Tables, compare


class FamilyEvidenceTests(TestCase):
    def test_jats_footnotes_do_not_change_identifiers(self):
        from oggi.plugins.paper_tables import jats_tables
        raw = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1234/panel</article-id>'
               b'</article-meta></front><body><table-wrap><table><tr><th>ID</th><th>Name</th></tr>'
               b'<tr><td>AT1G01010<xref ref-type="table-fn" rid="f1"><sup>a</sup></xref></td>'
               b'<td>A<xref ref-type="fn">b</xref>B<xref ref-type="gene">C</xref></td></tr>'
               b'</table></table-wrap></body></article>')
        result = jats_tables(raw, "10.1234/panel", "PMC001", "fixture")
        self.assertEqual(result["tables"][0]["rows"], [["AT1G01010", "ABC"]])

    def test_jats_tables_check_the_article_doi_and_expand_rows(self):
        from oggi.plugins.paper_tables import jats_tables, table_preview
        raw = (b'<article><front><article-meta><article-id pub-id-type="doi">10.1234/panel</article-id>'
               b'</article-meta></front><body><table-wrap id="t2"><table><thead><tr><th>ID</th></tr>'
               b'</thead><tbody><tr><td>sample &amp; control</td></tr></tbody></table></table-wrap></body></article>')
        data = jats_tables(raw, "10.1234/panel", "PMC001", "fixture")
        self.assertEqual(data["tables"][0]["anchor"], "t2")
        self.assertIn(b"sample &amp; control", table_preview(data))
        with self.assertRaisesRegex(ValueError, "mismatch"):
            jats_tables(raw, "10.1234/other", "PMC001", "fixture")

    def test_one_distant_reference_does_not_veto_profile_hits(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            proteins = folder / "genes.fa"
            proteins.write_text(">A\nAAA\n>B\nTTT\n>C\nMMM\n>D\nLLL\n")
            refs = folder / "panel.fa"
            refs.write_text(">r1\nAAA\n>r2\nTTT\n")
            def search(argv, **kwargs):
                if argv[0] == "hmmsearch":
                    Path(argv[argv.index("--tblout")+1]).write_text("A profile\nB profile\n")
                if argv[:2] == ["diamond", "blastp"]:
                    Path(argv[argv.index("--out")+1]).write_text("r1 A\nr1 A\nr2 A\nr2 C\n")

            profiles, panel = [["profile", "p.hmm"]], [["panel", str(refs)]]
            with patch.object(family.subprocess, "run", side_effect=search):
                args = profiles, panel, 1e-5, 1e-5, str(proteins), tmp, "assembly", 1
                selected = family.identification_caculation(*args, evidence=csv.writer(StringIO()))
                self.assertEqual(selected, {"A", "B"})
                self.assertEqual(family.identification_caculation(*args, require_reference=True), {"A"})
            report = summarize("assembly", profiles, panel, tmp, selected)
            self.assertEqual(report["tiers"], {"both":["A"], "profile_only":["B"], "blastp_only":["C"]})
            self.assertEqual(report["queries"][1]["exclusive_loci"], ["C"])
            self.assertEqual(report["queries"][0]["exclusive_hits"], 0)

    def test_compare_accepts_identify_directory_created_in_plan(self):
        from oggi.agents.analysis_dag.plan import validate
        from oggi.agents.analysis_dag.readiness import inspect_plan
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d/"manifest.tsv").write_text("assembly\tpep\tbed\nA\tgenes.fa\tgenes.bed\n")
            for name in ("genes.fa", "genes.bed", "family.hmm", "tables.json"):
                (d/name).touch()
            article = validate([{"tool":"paper-tables","args":["--doi","10.1234/test","-o","paper"],"inputs":["10.1234/test"]}])
            self.assertEqual(article[0]["inputs"], [])
            plan = validate([{"tool":"identify", "args":["--manifest","manifest.tsv","--hmm","family.hmm","-o","hits"]},
                             {"tool":"compare-loci","args":["--tables","tables.json","--table","table-1","--column","ID","--identify","hits","-o","result.json"],"inputs":["hits"]}])
            with patch("shutil.which", return_value="/bin/hmmsearch"):
                self.assertEqual(inspect_plan(plan,d), {"status":"ready","issues":[],"depends_on":[[],[1]]})

    def test_table_spans_footnotes_and_equal_counts_different_loci(self):
        html = """<section id="t1"><table><thead><tr><th rowspan="2">Class</th><th>Locus</th></tr>
        <tr><th>Gene<a href="#TF1-a"><sup>a</sup></a></th></tr></thead>
        <tbody><tr><th rowspan="3">Set</th><td>a</td></tr><tr><td>c</td></tr><tr><td>–</td></tr></tbody></table></section>"""
        page = Tables()
        page.feed(html)
        t = page.tables[0]
        self.assertEqual(t["columns"], ["Class","Locus / Gene"])
        self.assertEqual(t["rows"][1], ["Set","c"])
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            table = d/"tables.json"
            table.write_text(json.dumps(dict(doi="10.1234/test", url="https://example.com/p", tables=[t])))
            (d/"gene_to_assembly.tsv").write_text("X_a\tX\nX_b\tX\n")
            (d/"locus_evidence.tsv").write_text("assembly\tlocus\tprofile_pass\treference_files_hit\tselected\trule\tinput_locus\n"
                                                "X\tX_a\t1\t1\t1\tprofile\ta\nX\tX_b\t1\t0\t1\tprofile\tb\n"
                                                "X\tX_c\t0\t1\t0\tprofile\tc\n")
            out = d/"compare.json"
            args = oggi.command_parser("compare-loci").parse_args(["--tables",str(table),"--table","t1","--column","Locus / Gene","--identify",tmp,"-o",str(out)])
            compare(args)
            r = json.loads(out.read_text())
            self.assertEqual((r["distinct_paper_ids"], r["selected"], r["counts"]["shared"]), (2,2,1))
            self.assertEqual((r["loci"]["run_only"],r["loci"]["paper_only"],r["unassigned_rows"]), (["B"],["C"],1))
            t["rows"].append(["–","b"])
            table.write_text(json.dumps(dict(doi="10.1234/test", url="https://example.com/p", tables=[t])))
            args.member_column, args.output = "Class", str(d/"scoped.json")
            compare(args)
            scoped = json.loads(Path(args.output).read_text())
            self.assertEqual(scoped["excluded_rows"], 1)
            self.assertEqual(scoped["loci"]["run_only_listed_outside_paper_members"], ["B"])

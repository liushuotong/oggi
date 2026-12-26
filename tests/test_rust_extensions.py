"""Optional modes of the 17 tools originally marked partially covered."""

import csv
import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from test_rust_analysis import FILES as BASE

from oggi import command_parser
from oggi.agents.agents.desktop_workflow import prepare
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_tables import executable

gene = "##gff-version 3\nc\t.\tgene\t1\t8\t.\t+\t.\tID=g1\nc\t.\tmRNA\t1\t8\t.\t+\t.\tID=t1;Parent=g1\nc\t.\texon\t1\t2\t.\t+\t.\tParent=t1\nc\t.\texon\t6\t8\t.\t+\t.\tParent=t1\n"
FILES = {
    **{
        key: BASE[key]
        for key in (
            "m.tsv",
            "prot.fa",
            "in.fa",
            "l.tsv",
            "old.gff3",
            "b.tsv",
            "logo.txt",
        )
    },
    "a.gff3": gene,
    "b.gff3": gene.replace("exon\t1\t2", "exon\t1\t3"),
    "metrics.tsv": "group_id\tvariable\tscore\nA\tM\t2\nA\tM\t4\n",
    "dag.tsv": "source\ttarget\tvalue\nA\tB\t2\nA\tC\t1\nB\tD\t2\nC\tD\t1\n",
    "sets.tsv": "set\titem\nA\t1\nB\t2\nC\t3\nA\t4\nB\t4\nC\t4\n",
    "man.tsv": "chrom\tposition\tp\tname\nc\t1\t0.9\tweak\nc\t4\t0.01\thit\nd\t2\t0.3\tother\n",
    "xy.tsv": "x\ty\tname\n1\t3\tX&Y\n2\t6\tZ\n",
    "r.bed": "c\t0\t3\tone\t0\t-\nc\t1\t4\ttwo\t0\t+\n",
    "blocks.gtf": 'c\t.\texon\t3\t5\t.\t+\t.\tgene_id "g"; transcript_id "t";\n',
    "dirty.fa": ">a\nac1 -\nGtNx\n>b\nuCA\n",
}
CASES = {
    "qpcr-summary": "--input metrics.tsv --group-col group_id --metric-col variable --value-col score -o summary.tsv",
    "bubble-filter": "--input b.tsv --rank-by count --min-count 3 -o bubbles.svg",
    "super-corrplot": "--input m.tsv --bh -o corr.zip",
    "sankey-plot": "--input dag.tsv --multilevel -o multi.svg",
    "set-overlap": "--input sets.tsv -o sets.zip",
    "manhattan-plot": "--input man.tsv --threshold 0.05 --label-col name -o man.svg",
    "pan-core-table": "--input m.tsv --repeats 20 --seed 53 -o trends.zip",
    "genome-summary": "--input in.fa --extended -o genome.tsv",
    "split-records": "--input in.fa --annotations blocks.gtf --width 4 --avoid-genes -o parts.zip",
    "sequence-clean": "--input dirty.fa --convert rna-to-dna --only-atgc --case upper --reverse --complement dna -o clean.fa",
    "bed-extract": "--input in.fa --regions r.bed --stranded -o extract.fa",
    "genome-dotplot": "--input xy.tsv --diagonal --label-col name -o dot.svg",
    "annotation-diff": "--input a.gff3 --revised b.gff3 --exons -o changes.zip",
    "wgdi-export": "--input old.gff3 --lengths l.tsv --prefix Demo -o wgdi.zip",
    "protein-summary": "--input prot.fa --composition -o protein.tsv",
    "intron-gxf": "--input a.gff3 --append -o merged.gff3",
}


def fixtures(root):
    for key, value in FILES.items():
        (root / key).write_text(value, encoding="utf8")


@unittest.skipUnless(executable(), "build oggi-tables first")
class Extensions(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory(prefix="模式 5 ")
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        fixtures(self.root)

    def run_tool(self, key, line=None):
        args = command_parser(key).parse_args(shlex.split(line or CASES[key]))
        for field in (
            "input",
            "output",
            "annotations",
            "regions",
            "positions",
            "revised",
            "lengths",
        ):
            if getattr(args, field, None):
                setattr(args, field, str(self.root / getattr(args, field)))
        args.func(args)
        return Path(args.output)

    def test_agent_modes(self):
        plan = validate(
            [{"tool": k, "args": shlex.split(line)} for k, line in CASES.items()]
        )
        session = SimpleNamespace(workspace=self.root, steps=[])
        self.assertEqual(len(plan), 16)
        for k, line in CASES.items():
            self.assertFalse(prepare(session, {"tool": k, "args": line})["issues"])
        _, record = execute(plan, self.root, Event(), lambda *_: None)
        self.assertEqual(record["status"], "completed", record)

    def test_interactive_exports(self):
        for k in ("genome-dotplot", "manhattan-plot"):
            line = CASES[k].replace(".svg", ".html") + " --interactive"
            html = self.run_tool(k, line).read_text()
            self.assertIn("<circle data-point=", html)
            self.assertIn('id="save"', html)
            self.assertIn('id="restore"', html)
            self.assertIn("Content-Security-Policy", html)
            with self.assertRaises(SystemExit):
                self.run_tool(k, CASES[k] + " --interactive")

    def test_bubble_explorer(self):
        (self.root / "b.tsv").write_text(
            FILES["b.tsv"].replace("omit", "</script>&omit")
        )
        key = "bubble-filter"
        html = self.run_tool(
            key, "--input b.tsv --interactive --max-p 0.05 -o b.html"
        ).read_text()
        self.assertIn("&lt;/script&gt;&amp;omit", html)
        self.assertIn("keep", html)
        self.assertEqual(html.count("</script>"), 1)
        with self.assertRaises(SystemExit):
            self.run_tool(key, CASES[key] + " --interactive")

    def test_set_explorer(self):
        (self.root / "sets.tsv").write_text(
            FILES["sets.tsv"] + "A\t4\nD\t4\nE\t</script>\n"
        )
        with ZipFile(
            self.run_tool("set-overlap", "--input sets.tsv --interactive -o s.zip")
        ) as z:
            self.assertNotIn("venn.svg", z.namelist())
            self.assertIn("&lt;/script&gt;", z.read("index.html").decode())
            self.assertEqual(z.read("members.tsv").count(b"A\t4\n"), 1)
            self.assertEqual(len(z.read("members.tsv").splitlines()), 9)

    def test_midrank(self):
        (self.root / "m.tsv").write_text(
            "id\ta\tb\tc\td\te\tf\nX\t0\t-0\t2\t3\t4\t5\nY\t1\t4\t2\t3\t5\t6\n"
        )
        with ZipFile(
            self.run_tool(
                "super-corrplot", CASES["super-corrplot"] + " --method spearman"
            )
        ) as z:
            header, row = z.read("pairs.tsv").decode().splitlines()
            self.assertEqual(header, "left\tright\trho\tp_bh")
            self.assertAlmostEqual(
                float(row.split("\t")[2]), 0.753702346348183, places=12
            )
            self.assertAlmostEqual(
                float(row.split("\t")[3]), 0.08352328137326, places=12
            )
            self.assertIn(b"Spearman", z.read("heatmap.svg"))

    def test_explorer_plan(self):
        plan = validate(
            [
                {
                    "tool": k,
                    "args": shlex.split(
                        CASES[k].replace(".svg", ".html")
                        + (
                            " --method spearman"
                            if k == "super-corrplot"
                            else " --interactive"
                        )
                    ),
                }
                for k in ("super-corrplot", "bubble-filter", "set-overlap")
            ]
        )
        _, record = execute(plan, self.root, Event(), lambda *_: None)
        self.assertEqual(record["status"], "completed", record)

    def test_summary_csv_wide(self):
        import gzip

        (self.root / "results.csv.gz").write_bytes(
            gzip.compress(b'Export\nGroup,A,B\n"left,1",2,Absent\n"left,1",4,NA\n')
        )
        out = self.run_tool(
            "qpcr-summary",
            "--input results.csv.gz --header-row 2 --group-col Group --wide-cols 'A|B' --missing-label Absent -o result.tsv",
        )
        self.assertIn("left,1\tA\t2\t0\t3\t1.4142135623730951\t3", out.read_text())
        self.assertIn("left,1\tB\t0\t2\tNA\tNA\tNA", out.read_text())

    def test_summary_excel_long(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl required for workbook fixture")
        wb = Workbook()
        ws = wb.create_sheet("结果")
        ws.append(["Export"])
        ws.append(["group", "metric", "value"])
        ws.append(["A", "M", 2])
        ws.append(["A", "M", 4])
        ws.append(["A", "M", None])
        wb.save(self.root / "results.xlsx")
        args = "--input results.xlsx --header-row 2 --sheet 结果"
        out = self.run_tool("qpcr-summary", args + " -o result.tsv")
        self.assertIn("A\tM\t2\t1\t3\t1.4142135623730951\t3", out.read_text())
        with self.assertRaises(SystemExit):
            self.run_tool(
                "qpcr-summary", args.replace("结果", "Missing") + " -o bad.tsv"
            )

    def test_summary_invalid_export(self):
        path = self.root / "results.csv"
        for extra in [
            "--header-row 0",
            "--header-row 4",
            "--sheet first",
            "--wide-cols A|A",
            "--wide-cols group",
            "--missing-label 0",
            "--wide-cols Z",
            "",
        ]:
            path.write_text("group,A,B\nX,1,2\n")
            with self.assertRaises(SystemExit):
                self.run_tool(
                    "qpcr-summary",
                    "--input results.csv --wide-cols A|B " + extra + " -o bad.tsv"
                    if extra
                    else "--input results.csv -o bad.tsv",
                )
        for row in ["X,2", "X,abc,3", "X,NaN,3", "X,1,2,3"]:
            path.write_text("group,A,B\n" + row + "\n")
            with self.assertRaises(SystemExit):
                self.run_tool(
                    "qpcr-summary", "--input results.csv --wide-cols A|B -o bad.tsv"
                )
        self.assertFalse((self.root / "bad.tsv").exists())

    def test_summary_browser(self):
        key = "qpcr-summary"
        page = self.run_tool(
            key, CASES[key].replace("summary.tsv", "summary.html") + " --interactive"
        ).read_text()
        self.assertIn("sample_sd", page)
        self.assertIn("1.41421356237", page)
        with self.assertRaises(SystemExit):
            self.run_tool(key, CASES[key] + " --interactive")

    def assembly(self, data, *opts):
        import gzip

        (self.root / "stats.fa.gz").write_bytes(gzip.compress(data))
        return ZipFile(
            self.run_tool(
                "genome-summary",
                "--input stats.fa.gz --report -o report.zip " + " ".join(opts),
            )
        )

    def test_assembly_filter(self):
        from io import StringIO

        with self.assembly(
            b">x\r\nAcNN\r\nnnRY\r\n>y\nGCT\n>z\nN\n",
            "--minimum-length 3 --reference-size 20 --gap-size 4",
        ) as z:
            summary = next(
                csv.DictReader(StringIO(z.read("summary.tsv").decode()), delimiter="\t")
            )
            for k, v in {
                "input_total": "12",
                "total": "11",
                "records": "2",
                "N50": "8",
                "L50": "1",
                "median": "5.5",
                "gap_count": "1",
                "gap_bases": "4",
                "other_iupac": "2",
                "lowercase": "3",
                "NG50": "3",
                "LG50": "2",
                "NG90": "NA",
                "gc_fraction": "0.6",
            }.items():
                self.assertEqual(summary[k], v, k)
            self.assertIn(b"z\t1\tfalse", z.read("records.tsv"))
            self.assertEqual(len(z.read("distribution.tsv").splitlines()), 101)

    def test_assembly_long_lines(self):
        from io import StringIO

        with self.assembly(b">x\n" + b"N" * 131072 + b"\n>y\nnnnnnnnnnn") as z:
            s = next(
                csv.DictReader(StringIO(z.read("summary.tsv").decode()), delimiter="\t")
            )
            self.assertEqual(
                [
                    s[k]
                    for k in (
                        "gap_count",
                        "longest_n_run",
                        "gap_bases",
                        "gc_fraction",
                        "NG50",
                    )
                ],
                ["2", "131072", "131082", "NA", "NA"],
            )
            self.assertNotIn(b"NNNNNN", z.read("index.html"))

    def test_assembly_errors(self):
        for bad in (b">x\nA\n>x\nG", b">x\nAAA-", b">x\n", b">x\nG\n>y", b"ACT"):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.assembly(bad)
            self.assertFalse((self.root / "report.zip").exists())
        for opts in ("--minimum-length 20", "--gap-size 0", "--reference-size -1"):
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.assembly(b">x\nAAA", opts)
        with self.assertRaises(SystemExit):
            self.run_tool("genome-summary", CASES["genome-summary"] + " --gap-size 5")

    def test_length_curve(self):
        key = "genome-summary"
        with ZipFile(
            self.run_tool(
                key, CASES[key].replace("genome.tsv", "genome.zip") + " --distribution"
            )
        ) as z:
            rows = z.read("distribution.tsv").decode().splitlines()
            self.assertEqual(len(rows), 101)
            for i in range(1, 101):
                self.assertEqual(
                    rows[i], str(i) + ("\t8\t1\t8" if i <= 80 else "\t2\t2\t10")
                )
            self.assertEqual(len(z.read("records.tsv").splitlines()), 3)

    def test_dotplot_blocks(self):
        (self.root / "map.bed").write_text(
            "x\t0\t100\tA&1\ny\t0\t50\tB\nz\t0\t100\tC\n"
        )
        (self.root / "pairs.txt").write_text(
            "## Alignment 0: N=1 x&y plus\n0- 0: A&1 B 0\n## Alignment 1: N=1 z&y minus\n1- 0: C B 0\n"
        )
        args = "--input pairs.txt --positions map.bed "
        plot = ET.parse(self.run_tool("genome-dotplot", args + "-o p.svg"))
        points = plot.findall(".//{*}circle")
        self.assertEqual(
            [(float(p.get("cx")), float(p.get("cy"))) for p in points],
            [(312.5, 275.0), (767.5, 275.0)],
        )
        self.assertNotEqual(points[0].get("fill"), points[1].get("fill"))
        self.assertIn("A&1 ↔ B", points[0][0].text)
        page = self.run_tool(
            "genome-dotplot", args + "--interactive -o p.html"
        ).read_text()
        self.assertIn('data-name="A&amp;1 ↔ B"', page)
        self.assertIn("2 blocks · 2 anchors", page)

    def test_dotplot_block_errors(self):
        bed = "x\t0\t20\tA\ny\t0\t50\tB\n"
        report = "## Alignment 0: N=1 x&y plus\n0- 0: A B 0\n"
        for b, r in [
            (bed + bed, report),
            (bed.replace("20", "0"), report),
            (bed, report.replace("A B", "B A")),
            (bed, report.replace("A B", "X B")),
            (bed, report.replace("N=1", "N=2")),
            (bed, report.replace("0-", "1-")),
            (bed, report.replace("N=1", "N=2") + "0- 0: A B 0\n"),
            (bed, report.replace("A B 0", "A")),
        ]:
            (self.root / "map.bed").write_text(b)
            (self.root / "pairs.txt").write_text(r)
            with self.assertRaises(SystemExit):
                self.run_tool(
                    "genome-dotplot", "--input pairs.txt --positions map.bed -o bad.svg"
                )
            self.assertFalse((self.root / "bad.svg").exists())

    def test_dotplot_id_second(self):
        (self.root / "pairs.txt").write_text(
            "## Alignment 0: N=1 x&y plus\n0- 0: 42 B 0\n"
        )
        args = "--input pairs.txt --positions pos.tsv --id-second "
        path = self.root / "pos.tsv"
        path.write_text("x\t42\t1\t1\ny\tB\t2\t3\n")
        plot = ET.parse(self.run_tool("genome-dotplot", args + "-o p.svg"))
        point = plot.find(".//{*}circle")
        self.assertEqual(float(point.get("cx")), 540)
        self.assertEqual(float(point.get("cy")), 210)
        self.assertIn("42 ↔ B", point[0].text)
        for start in [0, 2]:
            path.write_text(f"x\t42\t{start}\t1\ny\tB\t2\t3\n")
            with self.assertRaises(SystemExit):
                self.run_tool("genome-dotplot", args + "-o bad.svg")
        with self.assertRaises(SystemExit):
            self.run_tool("genome-dotplot", "--input pairs.txt --id-second -o bad.svg")
        self.assertFalse((self.root / "bad.svg").exists())

    def test_dotplot_positions_contract(self):
        from oggi.plugins.rust_suite import sources

        for extra, expected in [
            ("", ["xy.tsv"]),
            (" --positions genes.bed", ["xy.tsv", "genes.bed"]),
        ]:
            args = command_parser("genome-dotplot").parse_args(
                shlex.split("--input xy.tsv -o result.svg" + extra)
            )
            self.assertEqual(sources(args), expected)
        for flag in ["--diagonal", "--x-col custom", "--label-col label"]:
            with self.assertRaises(SystemExit):
                self.run_tool(
                    "genome-dotplot",
                    "--input xy.tsv --positions xy.tsv -o bad.svg " + flag,
                )

    def test_coordinate_selection(self):
        key = "genome-dotplot"
        (self.root / "xy.tsv").write_text("v\tu\tname\n3\t1\tfirst\n6\t2\tsecond\n")
        out = self.run_tool(key, CASES[key] + " --x-col u --y-col v")
        self.assertIn("u (x) · v (y)", out.read_text())
        with self.assertRaises(SystemExit):
            self.run_tool(
                key, CASES[key].replace("dot.svg", "bad.svg") + " --x-col u --y-col u"
            )

    def compare_transcripts(self, old, new):
        for name, data in [("a.gff3", old), ("b.gff3", new)]:
            (self.root / name).write_text(data)
        return ZipFile(
            self.run_tool(
                "annotation-diff",
                "--input a.gff3 --revised b.gff3 --transcripts --details -o structural.zip",
            )
        )

    def test_transcript_reassignment(self):
        first = gene.splitlines()
        shared = first[:3] + [first[2].replace("t1", "t2")]
        before = "\n".join(shared + [first[3], first[4].replace("t1", "t2")])
        after = "\n".join(shared + [first[3].replace("t1", "t2"), first[4]])
        with self.compare_transcripts(before, after) as z:
            self.assertIn(b"g1\tchanged", z.read("changes.tsv"))
            self.assertIn(b"changed_exons\t2", z.read("transcript_summary.tsv"))
            self.assertEqual(len(z.read("exon_changes.tsv").splitlines()), 5)
            self.assertIn(b"g1\tg1\tretained\t2\tt1,t2", z.read("parent_links.tsv"))
            self.assertIn(b"g1\ttranscript_changed\tt1\tt1", z.read("details.tsv"))

    def test_transcript_multiple_parents(self):
        lines = gene.splitlines()
        old = "\n".join(
            [
                lines[1],
                lines[1].replace("g1", "g2"),
                lines[2].replace("Parent=g1", "Parent=g1,g2"),
                lines[3],
                lines[3],
            ]
        )
        new = "\n".join(reversed(old.splitlines())).replace("g1,g2", "g2,g1")
        with self.compare_transcripts(old, new) as z:
            self.assertIn(b"unchanged\t2", z.read("summary.tsv"))
            self.assertIn(b"unchanged\t1", z.read("transcript_summary.tsv"))
            self.assertEqual(len(z.read("parent_links.tsv").splitlines()), 1)

    def test_transcript_parent_links(self):
        lines = gene.splitlines()
        old = gene + lines[2].replace("t1", "t2") + "\n"
        new = (
            gene
            + lines[1].replace("g1", "g2")
            + "\n"
            + lines[2].replace("t1", "t2").replace("Parent=g1", "Parent=g2")
            + "\n"
        )
        with self.compare_transcripts(old, new) as z:
            self.assertIn(b"changed_parents\t1", z.read("transcript_summary.tsv"))
            self.assertEqual(z.read("parent_links.tsv").count(b"one_to_many"), 2)
            self.assertIn(b"g2\tadded", z.read("changes.tsv"))
            self.assertIn(b"g1\tchanged", z.read("changes.tsv"))

    def test_transcript_rejects_invalid_structure(self):
        for bad in [
            gene.replace("Parent=g1", "Parent=missing"),
            gene.replace("Parent=t1", "Parent=t1,t1"),
            gene.replace("mRNA\t1\t8", "mRNA\t2\t8"),
            gene.replace("mRNA\t1\t8", "mRNA\t1\t9"),
            gene.replace("exon\t1\t2\t.\t+", "exon\t1\t2\t.\t-"),
            gene.replace("ID=t1", "ID=t1;ID=t2"),
        ]:
            with self.subTest(data=bad), self.assertRaises(SystemExit):
                self.compare_transcripts(gene, bad)
            self.assertFalse((self.root / "structural.zip").exists())

    def test_field_changes(self):
        key = "annotation-diff"
        with ZipFile(self.run_tool(key, CASES[key] + " --details")) as z:
            self.assertEqual(
                z.read("details.tsv").decode().splitlines(),
                ["id\tfield\told\tnew", "g1\texon\t1-2\t", "g1\texon\t\t1-3"],
            )

    def test_overlap_candidates(self):
        def write(name, rows):
            (self.root / name).write_text(
                "##gff-version 3\n"
                + "".join(
                    f"{chrom}\t.\tgene\t{x}\t{y}\t.\t{strand}\t.\tID={key}\n"
                    for key, x, y, strand, chrom in rows
                )
            )

        write(
            "a.gff3",
            [
                ("a", 1, 5, "+", "c"),
                ("b", 6, 9, "+", "c"),
                ("c", 10, 10, "+", "c"),
                ("keep", 1, 12, "+", "c"),
            ],
        )
        write(
            "b.gff3",
            [
                ("d", 1, 3, "+", "c"),
                ("e", 5, 9, "+", "c"),
                ("f", 10, 10, "+", "c"),
                ("keep", 1, 10, "+", "c"),
                ("x", 1, 10, "-", "c"),
                ("y", 1, 10, ".", "c"),
                ("z", 1, 10, "+", "other"),
            ],
        )
        with ZipFile(
            self.run_tool(
                "annotation-diff",
                "--input a.gff3 --revised b.gff3 --overlaps -o diff.zip",
            )
        ) as z:
            self.assertEqual(
                z.read("overlaps.tsv").decode().splitlines()[1:],
                [
                    "a\td\tone_to_many\t3\t5\t3\t2\t1",
                    "a\te\tmany_to_many\t1\t5\t5\t2\t2",
                    "b\te\tmany_to_one\t4\t4\t5\t1\t2",
                    "c\tf\tsame_bounds\t1\t1\t1\t1\t1",
                ],
            )

    def test_overlap_no_id_changes(self):
        with ZipFile(
            self.run_tool(
                "annotation-diff", CASES["annotation-diff"] + " --overlaps --details"
            )
        ) as z:
            self.assertEqual(len(z.read("overlaps.tsv").splitlines()), 1)
            self.assertIn(b"g1\tchanged", z.read("changes.tsv"))

    def test_protein_properties(self):
        (self.root / "prot.fa").write_text(
            ">all\nacdefghiklmnpqrstvwy*\n>single\nA\n>pair\nCCWYY\n"
        )
        with self.run_tool(
            "protein-summary", CASES["protein-summary"] + " --diversity --properties"
        ).open() as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        self.assertEqual([len(r) for r in rows], [55, 55, 55])
        for r, mass, pi, charge in zip(
            rows,
            [2394.124902, 89.047678, 736.234902],
            [6.78455, 5.57, 5.5101],
            [-0.12492899, -0.20412541, -0.26169837],
        ):
            self.assertAlmostEqual(float(r["monoisotopic_mass_Da"]), mass, places=6)
            self.assertAlmostEqual(float(r["theoretical_pI"]), pi, delta=0.0001)
            self.assertAlmostEqual(float(r["net_charge_pH7"]), charge, places=7)
        self.assertEqual(rows[0]["aromatic_fraction"], "0.15000000")
        self.assertEqual(rows[0]["aliphatic_index"], "58.500000")
        self.assertEqual(rows[2]["epsilon280_reduced_M-1_cm-1"], "8480")
        self.assertEqual(rows[2]["epsilon280_paired_M-1_cm-1"], "8605")

    def test_protein_properties_bounds(self):
        (self.root / "prot.fa").write_text(
            ">acid\nDDD\n>base\nRRR\n>outside\n" + "R" * 110 + "\n"
        )
        with self.run_tool(
            "protein-summary", "--input prot.fa --properties -o p.tsv"
        ).open() as f:
            a, b, c = list(csv.DictReader(f, delimiter="\t"))
        self.assertEqual((a["acidic_DE"], b["basic_KR"]), ("3", "3"))
        self.assertLess(float(a["theoretical_pI"]), 4.5)
        self.assertGreater(float(b["theoretical_pI"]), 11.9)
        self.assertEqual(c["theoretical_pI"], "NA")

    def test_protein_properties_invalid(self):
        for invalid in ["AC*C", "AC**", "*", "ABC", "XX"]:
            (self.root / "prot.fa").write_text(">good\nACD\n>bad\n" + invalid + "\n")
            with self.assertRaises(SystemExit):
                self.run_tool(
                    "protein-summary", CASES["protein-summary"] + " --properties"
                )
            self.assertFalse((self.root / "protein.tsv").exists())
        (self.root / "prot.fa").write_text(">legacy\nAC*C\n")
        self.assertEqual(
            self.run_tool("protein-summary", "--input prot.fa -o old.tsv")
            .read_text()
            .splitlines()[0],
            "id\tlength\taverage_mass_Da\tgravy",
        )

    def test_entropy(self):
        key = "protein-summary"
        (self.root / "prot.fa").write_text(">one\nAAAA\n>two\nAACC\n>four\nACDE\n")
        rows = self.run_tool(key, CASES[key] + " --diversity").read_text().splitlines()
        self.assertEqual(
            [row.split("\t")[-2:] for row in rows[1:]],
            [["1", "0"], ["2", "1"], ["4", "2"]],
        )

    def test_graphics(self):
        for k in ("bubble-filter", "sankey-plot", "manhattan-plot", "genome-dotplot"):
            data = self.run_tool(k).read_text()
            ET.fromstring(data)
            if k == "bubble-filter":
                self.assertIn("omit", data)
                self.assertNotIn("keep", data)
            if k == "sankey-plot":
                self.assertEqual(data.count("<path "), 4)
                self.assertIn("B → D", data)
            if k == "manhattan-plot":
                self.assertIn(">hit</text>", data)
                self.assertNotIn(">weak</text>", data)
                self.assertIn("p = 0.05", data)
            if k == "genome-dotplot":
                self.assertIn("y=x", data)
                self.assertIn("X&amp;Y", data)
        with ZipFile(self.run_tool("set-overlap")) as z:
            root = ET.fromstring(z.read("venn.svg"))
            self.assertEqual(
                [x.text for x in root.findall(".//{*}text")][-7:], list("1101001")
            )

    def test_four_set_geometry(self):
        import math

        lines = ["set\titem"]
        for mask in range(1, 16):
            for n in range(mask):
                for i, key in enumerate("ABCD"):
                    if mask & (1 << i):
                        lines.append(f"{key}\t{mask}_{n}")
        (self.root / "sets.tsv").write_text("\n".join(lines + [lines[-1]]))
        with ZipFile(self.run_tool("set-overlap")) as z:
            fig = ET.fromstring(z.read("venn.svg"))
        shapes = fig.findall(".//{*}ellipse")
        self.assertEqual(len(shapes), 4)
        labels = fig.findall(".//{*}text[@data-mask]")
        self.assertEqual(len(labels), 15)
        for mask, label in enumerate(labels, 1):
            self.assertEqual(int(label.text), mask)
            geometry = 0
            for i, shape in enumerate(shapes):
                angle = math.radians(
                    float(shape.get("transform").split("(")[1].split()[0])
                )
                x = float(label.get("x")) - float(shape.get("cx"))
                y = float(label.get("y")) - float(shape.get("cy"))
                a = (x * math.cos(angle) + y * math.sin(angle)) / float(shape.get("rx"))
                b = (y * math.cos(angle) - x * math.sin(angle)) / float(shape.get("ry"))
                if a * a + b * b < 1:
                    geometry |= 1 << i
            self.assertEqual(geometry, mask)

    def test_dense_labels(self):
        rows = [f"c\t4\t0.01\tmarker{i}" for i in range(30)]
        (self.root / "man.tsv").write_text(
            "chrom\tposition\tp\tname\n" + "\n".join(rows)
        )
        fig = ET.parse(self.run_tool("manhattan-plot"))
        labels = [
            x for x in fig.findall(".//{*}text") if (x.text or "").startswith("marker")
        ]
        self.assertGreater(len(labels), 1)
        self.assertEqual(len(labels), len({x.get("y") for x in labels}))
        self.assertEqual(len(fig.findall(".//{*}circle/{*}title")), 30)

    def test_statistics(self):
        from io import BytesIO

        import numpy as np
        from scipy.stats import false_discovery_control

        self.assertIn("A\tM\t2\t0\t3", self.run_tool("qpcr-summary").read_text())
        with ZipFile(self.run_tool("super-corrplot")) as z:

            def matrix(k):
                return np.loadtxt(BytesIO(z.read(k)), skiprows=1, usecols=(1, 2, 3))

            raw, q = matrix("pvalues.tsv"), matrix("adjusted.tsv")
            ix = np.triu_indices(3, 1)
            np.testing.assert_allclose(q[ix], false_discovery_control(raw[ix]))
            np.testing.assert_allclose(q, q.T)
            self.assertIn(b"BH adjusted", z.read("heatmap.svg"))
        with ZipFile(self.run_tool("pan-core-table")) as z:
            ET.fromstring(z.read("trend.svg"))
            draws = z.read("draws.tsv")
            self.assertEqual(len(draws.splitlines()), 81)
            self.assertTrue(
                all(r.endswith(b"\t4\t3\t2\t1") for r in draws.splitlines()[4::4])
            )
        with ZipFile(
            self.run_tool(
                "pan-core-table",
                CASES["pan-core-table"].replace("trends.zip", "repeat.zip"),
            )
        ) as z:
            self.assertEqual(draws, z.read("draws.tsv"))

    def test_records(self):
        self.assertEqual(
            self.run_tool("sequence-clean").read_text(), ">a\nACGT\n>b\nTGA\n"
        )
        self.assertEqual(
            self.run_tool("bed-extract").read_text(), ">one\nCGT\n>two\nCGT\n"
        )
        self.assertEqual(
            self.run_tool("genome-summary").read_text().splitlines()[1].split()[-3:],
            ["2", "2", "6.8"],
        )
        with self.run_tool("protein-summary").open() as f:
            row = next(csv.DictReader(f, delimiter="\t"))
            self.assertEqual(row["A_pct"], "25")
            self.assertEqual(
                sum(int(v) for k, v in row.items() if k.endswith("_count")), 4
            )

    def test_annotations(self):
        self.assertIn(
            gene + "c\toggi\tintron\t3\t5", self.run_tool("intron-gxf").read_text()
        )
        with ZipFile(self.run_tool("wgdi-export")) as z:
            self.assertIn(b"c\tDemo000001\t1\t1\t+\t1\tg2", z.read("genes.gff"))
        with ZipFile(self.run_tool("annotation-diff")) as z:
            self.assertIn(b"g1\tchanged", z.read("changes.tsv"))
        with ZipFile(self.run_tool("split-records")) as z:
            self.assertIn(b"c\tc.part2\t3\t6", z.read("map.tsv"))
            self.assertIn(b"c.part2\t.\texon\t1\t3", z.read("parts.gtf"))
            self.assertEqual(
                z.read("parts.fa").splitlines()[1::2], [b"AC", b"GTNA", b"CG", b"GG"]
            )

    def test_reject_invalid(self):
        for cmd, key, value in [
            ("sankey-plot", "dag.tsv", FILES["dag.tsv"] + "D\tA\t1\n"),
            (
                "split-records",
                "blocks.gtf",
                FILES["blocks.gtf"].replace("3\t5", "1\t5"),
            ),
            ("bed-extract", "r.bed", "c\t1\t4\n"),
            ("annotation-diff", "a.gff3", gene.replace("Parent=t1", "Parent=unknown")),
            ("intron-gxf", "a.gff3", gene.replace("exon", "intron")),
            ("manhattan-plot", "man.tsv", FILES["man.tsv"].replace("name", "other")),
        ]:
            with self.subTest(cmd=cmd):
                fixtures(self.root)
                (self.root / key).write_text(value)
                with self.assertRaises(SystemExit):
                    self.run_tool(cmd)
                self.assertFalse((self.root / CASES[cmd].split()[-1]).exists())

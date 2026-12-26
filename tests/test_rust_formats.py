"""Independent hand-calculated expectations on short, existing result files."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import FORMATS
from oggi.plugins.rust_tables import executable

DATA = {
    "paf-differences": (
        "q\t20\t2\t10\t+\tt\t50\t5\t12\t5\t9\t60\tcs:Z::2*ac+tt:2-g:1\n",
        "1\tt\t8\t8\tq\t5\t7\t+\tinsertion\t2",
    ),
    "domain-extract": (">test\nACDEFG\n", ">test\nCDE\n"),
    "ani-matrix": ("a\tb\t90\t1\t2\nb\ta\t89\t3\t5\n", "a\tNA\t90"),
    "interpro-table": (
        "a\tmd5\t10\tTest\tS\tLabel\t1\t5\t1\tT\tdate\tIPR1\tItem\n",
        "a\tTest\tS\t1\t5\tIPR1\tItem",
    ),
    "annotation-lookup": ("a\nb\n", "a\ttext\na\ttext2\nb\t\n"),
    "alignment-summary": (">a\nA-TC\n>b\nAGTA\n", "2\t4\t1\t0.125\t2"),
    "sam-flags": (
        "@HD\tVN:1.6\nq\t4\t*\t0\t0\t*\t*\t0\t0\t*\t*\nr\t512\tc\t1\t30\t1M\t*\t0\t0\tA\t!\n",
        "mapped\t0\t1",
    ),
    "vcf-summary": (
        "##fileformat=VCFv4.3\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\nc\t4\t.\tA\tC,G\t.\tPASS\t.\nc\t5\t.\tAT\tA\t.\t.\t.\n",
        "c\t2\t1\t1\t0\t1\t1\t0",
    ),
    "tabular-hits": (
        "x\ty\t95\t20\t1\t0\t1\t20\t1\t20\t0.1\t30\nx\ty\t90\t20\t2\t0\t1\t20\t1\t20\t0.2\t20\n",
        "x\t2\t1\t30",
    ),
    "paf-summary": (
        "x\t10\t0\t4\t+\tc\t20\t1\t5\t4\t4\t60\ny\t10\t0\t4\t-\tc\t20\t3\t7\t4\t4\t50\n",
        "c\t20\t2\t1\t6",
    ),
    "psl-summary": (
        "5\t0\t0\t0\t0\t0\t0\t0\t+\tx\t5\t0\t5\tc\t20\t4\t9\t1\t5,\t0,\t4,\n",
        "x\t1\t1\t5",
    ),
    "peak-summary": (
        "c\t0\t4\tone\t5\t.\t3\t2\t1\t2\nc\t4\t10\ttwo\t6\t.\t7\t4\t1\t2\n",
        "c\t2\t5\t5",
    ),
    "fimo-summary": (
        "motif_id\tsequence_name\tp-value\nA\tx\t0.01\nA\tx\t0.02\n# end\n",
        "A\t2\t1\t0.01",
    ),
}
CASES = {
    k: f"--input {k}.txt "
    + ("--mapping map.tsv " if k == "annotation-lookup" else "")
    + (
        "--matches domains.tsv --domain S -o domain-extract.faa"
        if k == "domain-extract"
        else f"-o {k}.tsv"
    )
    for k in DATA
}


def fixtures(root):
    (root / "domains.tsv").write_text("id\tsignature\tstart\tend\ntest\tS\t2\t4\n")
    (root / "map.tsv").write_text("id\tannotation\na\ttext\na\ttext2\n")
    for k, (data, _) in DATA.items():
        (root / (k + ".txt")).write_text(data)


@unittest.skipUnless(executable(), "build oggi-tables first")
class Formats(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="格式 9 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def ani_run(self, script, *, members=None, data=b">x\nACGT\n"):
        import gzip
        import zipfile
        from unittest.mock import patch

        src = self.root / "input.zip"
        if members is None:
            src = self.root / "first.fa.gz"
            src.write_bytes(gzip.compress(data))
            other = self.root / "second.fa"
            other.write_bytes(b">y\nacgt\n")
            opts = ["pair", "--other", str(other)]
        else:
            with zipfile.ZipFile(src, "w") as z:
                for name in members:
                    z.writestr(name, data)
            opts = ["batch"]
        backend = self.root / "mock FastANI"
        backend.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        backend.chmod(0o700)
        args = command_parser("ani-matrix").parse_args(
            ["--input", str(src), "--mode", *opts, "-o", str(self.root / "result.zip")]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(backend)
        ):
            args.func(args)
        with zipfile.ZipFile(args.output) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_ani_pair(self):
        files = self.ani_run(
            "grep -q ACGT G0002.fa\nprintf 'G0002.fa\\tG0001.fa\\t95\\t1\\t4\\n' > hits.tsv"
        )
        self.assertEqual(
            files["ani.tsv"],
            "query\tG0001.fa\tG0002.fa\nG0001.fa\tNA\tNA\nG0002.fa\t95\tNA\n",
        )
        self.assertIn("G0002.fa\t0.25\tNA", files["fraction.tsv"])
        self.assertIn("first.fa.gz\t1\t4", files["manifest.tsv"])

    def test_ani_empty_report(self):
        files = self.ani_run(": >hits.tsv", members=["a/一.fa", "b.FNA", "c.fasta"])
        self.assertEqual(files["ani.tsv"].count("NA"), 9)
        self.assertEqual(files["pairs.tsv"], "")

    def test_ani_reject_invalid_fasta(self):
        for data in [b"ACGT", b">empty\n>x\nA", b">a\n123", b">a\n"]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.ani_run(": >hits.tsv", data=data)

    def test_ani_reject_zip(self):
        for members in [["a.fa"], ["a.fa", "../b.fa"], ["a.fa", "x.txt"]]:
            with self.subTest(members=members), self.assertRaises(SystemExit):
                self.ani_run(": >hits.tsv", members=members)

    def test_ani_backend_failure(self):
        for script in ["exit 1", "true", "echo invalid >hits.tsv"]:
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.ani_run(script)

    def test_ani_reject_bad_pairs(self):
        row = "G0001.fa\tG0002.fa\t88\t1\t2"
        for s in [
            row + "\n" + row,
            row.replace("G0002", "unknown"),
            row.replace("88", "105"),
            row.replace("1\t2", "4\t2"),
        ]:
            with self.subTest(row=s), self.assertRaises(SystemExit):
                self.ani_run(f"echo '{s}' >hits.tsv")

    def macs(self, script, *opts, data="chr1\t0\t8\n"):
        from unittest.mock import patch

        src = self.root / "样例.bed"
        src.write_text(data)
        backend = self.root / "mock MACS2"
        backend.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        backend.chmod(0o700)
        args = command_parser("peak-summary").parse_args(
            [
                "--input",
                str(src),
                "--mode",
                "fragments",
                "--genome-size",
                "100000",
                "-o",
                str(self.root / "result.zip"),
                *opts,
            ]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(backend)
        ):
            args.func(args)
        return Path(args.output)

    def test_macs_narrow(self):
        from zipfile import ZipFile

        with ZipFile(
            self.macs("""test "$*" = "callpeak -t sample.bed -f BEDPE -g 100000 -q 0.05 -n oggi"
printf 'chr1\\t0\\t8\\tp1\\t10\\t.\\t3\\t2\\t1\\t4\\n' >oggi_peaks.narrowPeak
printf 'chr\\tstart\\tend\\tlength\\tname\\nchr1\\t1\\t8\\t8\\tp1\\n' >oggi_peaks.xls
touch oggi_summits.bed""")
        ) as z:
            self.assertIn(b"chr1\t1\t8\t3", z.read("summary.tsv"))
            self.assertIn(b"BEDPE\t1\t0\t1", z.read("counts.tsv"))

    def test_macs_broad_empty(self):
        from zipfile import ZipFile

        with ZipFile(
            self.macs(
                """test "$*" = "callpeak -t sample.bed -f BED -g 100000 -q 0.05 -n oggi --nomodel --extsize 80 --broad --broad-cutoff 0.1"
touch oggi_peaks.broadPeak oggi_peaks.gappedPeak
printf 'chr\\tstart\\tend\\tname\\n' >oggi_peaks.xls""",
                "--broad",
                "--mode",
                "bed6",
                "--extension",
                "80",
                data="chr1\t0\t8\tx\t1\t+\n",
            )
        ) as z:
            self.assertEqual(len(z.read("summary.tsv").splitlines()), 1)
            self.assertIn(b"BED\t1\t0\t0", z.read("counts.tsv"))

    def test_macs_empty_xls_comments(self):
        from zipfile import ZipFile

        with ZipFile(
            self.macs("""touch oggi_peaks.narrowPeak oggi_summits.bed
echo '# This file is generated by MACS version 2.2.9.1' >oggi_peaks.xls""")
        ) as z:
            self.assertIn(b"BEDPE\t1\t0\t0", z.read("counts.tsv"))

    def test_macs_invalid_outputs(self):
        for script in (
            "exit 2",
            "touch oggi_peaks.narrowPeak",
            """printf 'chr1\\t0\\t8\\tp1\\t10\\t.\\t3\\t2\\t1\\t4\\n' >oggi_peaks.narrowPeak
printf 'chr\\tstart\\tend\\tlength\\tname\\nchr1\\t0\\t8\\t8\\tp1\\n' >oggi_peaks.xls
touch oggi_summits.bed""",
        ):
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.macs(script)
            self.assertFalse((self.root / "result.zip").exists())

    def test_macs_reject_bad_input(self):
        marker = self.root / "started"
        for data, mode in [
            ("x\t5\t3", "fragments"),
            ("x\t0\t3\ty\t0\t4", "fragments"),
            ("x\t0\t3\tx\t0\t.", "bed6"),
            ("x\t0\t9999999999", "fragments"),
        ]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.macs(f"touch '{marker}'", "--mode", mode, data=data)
            self.assertFalse(marker.exists())

    def test_macs_options(self):
        for opts in (
            ["--extension", "10"],
            ["--genome-size", "0"],
            ["--broad", "--broad-cutoff", "0.01"],
            ["--qvalue", "nan"],
            ["--mode", "summary"],
        ):
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.macs("exit 0", *opts)

    def mafft(self, script, *opts, data=">甲:1 desc\nA-T.C\n>b\nAGTC\n"):
        from unittest.mock import patch

        src = self.root / "原始.fa"
        src.write_text(data)
        backend = self.root / "mock mafft"
        backend.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        backend.chmod(0o700)
        args = command_parser("alignment-summary").parse_args(
            [
                "--input",
                str(src),
                "--strategy",
                "auto",
                "-o",
                str(self.root / "report.zip"),
                *opts,
            ]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(backend)
        ):
            args.func(args)
        return Path(args.output)

    def test_mafft_report(self):
        from zipfile import ZipFile

        with ZipFile(
            self.mafft(
                """test "$*" = "--localpair --maxiterate 1000 --nuc --inputorder --thread 2 records.fa"
grep -q '^ATC$' records.fa
echo 'example' >&2
printf '>R1\\na-tc\\n>R2\\nagtc\\n'""",
                "--strategy",
                "linsi",
                "--kind",
                "dna",
                "--threads",
                "2",
            )
        ) as z:
            self.assertEqual(
                z.read("aligned.fa").decode(), ">甲:1 desc\na-tc\n>b\nagtc\n"
            )
            self.assertIn(b"2\t4\t1\t0.125\t3", z.read("summary.tsv"))
            self.assertIn(b"linsi\tdna\t2", z.read("settings.tsv"))
            self.assertIn(b"example", z.read("mafft.log"))

    def test_mafft_fasta(self):
        file = self.mafft(
            """test "$*" = "--auto --amino --inputorder --thread 0 records.fa"
printf '>R1\\nA-TC\\n>R2\\nAGTC\\n'""",
            "--kind",
            "protein",
            "-o",
            str(self.root / "out.fa"),
        )
        self.assertEqual(file.read_text(), ">甲:1 desc\nA-TC\n>b\nAGTC\n")

    def test_mafft_wrong_results(self):
        for script in (
            "exit 2",
            "echo '>R1\nATC'",
            "echo '>R1\nATC\n>R2\nAGTC'",
            "echo '>R1\nA-GC\n>R2\nAGTC'",
            "echo '>R2\nAGTC\n>R1\nA-TC'",
            "echo '>R1\nA-TC\n>R1\nAGTC'",
        ):
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.mafft(script)
            self.assertFalse((self.root / "report.zip").exists())

    def test_mafft_invalid_input(self):
        marker = self.root / "started"
        for data in (
            ">a\nACG\n",
            ">a\nATC\n>a desc\nTTT\n",
            ">a\n---\n>b\nATA\n",
            ">a\nA!C\n>b\nAAA\n",
        ):
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.mafft(f"touch '{marker}'", data=data)
            self.assertFalse(marker.exists())

    def test_mafft_contract(self):
        from unittest.mock import patch

        for opts in (
            ["--kind", "dna"],
            ["--strategy", "auto"],
            ["--strategy", "ginsi", "--threads", "-1", "-o", "out.fa"],
        ):
            args = command_parser("alignment-summary").parse_args(
                [
                    "--input",
                    str(self.root / "alignment-summary.txt"),
                    "-o",
                    "x.tsv",
                    *opts,
                ]
            )
            with self.assertRaises(SystemExit):
                args.func(args)
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            self.assertRaisesRegex(SystemExit, "Install MAFFT"),
        ):
            args = command_parser("alignment-summary").parse_args(
                [
                    "--input",
                    str(self.root / "alignment-summary.txt"),
                    "--strategy",
                    "auto",
                    "-o",
                    str(self.root / "out.fa"),
                ]
            )
            args.func(args)

    def extract_domains(
        self, table, *opts, fa=">a first\nABCDEFGHIJ*\n>b\nABC\n", zipped=False
    ):
        from zipfile import ZipFile

        src = self.root / "records.faa"
        src.write_text(fa)
        match = self.root / ("matches.zip" if zipped else "matches.tsv")
        if zipped:
            with ZipFile(match, "w") as z:
                z.writestr("matches.tsv", table)
        else:
            match.write_text(table)
        out = self.root / "result.zip"
        args = command_parser("domain-extract").parse_args(
            [
                "--input",
                str(src),
                "--matches",
                str(match),
                "--domain",
                "D",
                "--report",
                "-o",
                str(out),
                *opts,
            ]
        )
        args.func(args)
        with ZipFile(out) as z:
            return z.read("domains.faa").decode(), z.read("locations.tsv").decode()

    spans = (
        "id\tsignature\tstart\tend\na\tD\t8\t10\na\tD\t1\t3\na\tD\t1\t3\na\tD\t6\t6\n"
    )
    fragments = "id\tentry\tlocation\tfragment\tstart\tend\tlength\na\tD\t1\t2\t9\t10\t10\na\tD\t1\t1\t1\t2\t10\n"

    def test_domain_copies(self):
        fa, report = self.extract_domains(self.spans)
        self.assertEqual(fa, ">a__copy1\nABC\n>a__copy2\nF\n>a__copy3\nHIJ\n")
        self.assertIn("b\tD\t0\t\t0\tnot_found", report)

    def test_domain_longest_tie(self):
        fa, report = self.extract_domains(self.spans, "--copies", "longest")
        self.assertEqual(fa, ">a\nABC\n")
        self.assertEqual(report.count("skipped"), 2)

    def test_domain_fragment_zip(self):
        fa, report = self.extract_domains(self.fragments, zipped=True)
        self.assertEqual(fa, ">a\nABIJ\n")
        self.assertIn("1-2,9-10\t4", report)

    def test_domain_interpro(self):
        fa, _ = self.extract_domains(
            "id\tsignature\tinterpro\tstart\tend\na\tF\tD\t2\t4\n", "--by", "interpro"
        )
        self.assertEqual(fa, ">a\nBCD\n")

    def test_domain_invalid(self):
        for table in [
            self.spans.replace("8\t10", "8\t11"),
            self.spans.replace("8\t10", "0\t3"),
            self.spans.replace("a\tD", "x\tD"),
            self.spans.replace("a\tD", "a\tX"),
            self.fragments.replace("9\t10\t10", "2\t10\t10"),
            self.fragments.replace("9\t10\t10", "9\t10\t11"),
            self.fragments.replace("1\t2\t9", "1\t3\t9"),
            self.fragments.replace("1\t2\t9", "1\t1\t9"),
        ]:
            with self.subTest(table=table), self.assertRaises(SystemExit):
                self.extract_domains(table)
            self.assertFalse((self.root / "result.zip").exists())

    def test_domain_strict(self):
        with self.assertRaisesRegex(SystemExit, "Multiple locations"):
            self.extract_domains(self.spans, "--copies", "strict")

    def test_domain_label_collision(self):
        with self.assertRaisesRegex(SystemExit, "collision"):
            self.extract_domains(
                self.spans + "a__copy1\tD\t1\t1\n", fa=">a\nABCDEFGHIJ\n>a__copy1\nA\n"
            )

    def difference_report(self, data):
        import gzip
        from zipfile import ZipFile

        src = self.root / "compare.paf.gz"
        src.write_bytes(gzip.compress(data.encode()))
        dest = self.root / "report.zip"
        args = command_parser("paf-differences").parse_args(
            ["--input", str(src), "--report", "-o", str(dest)]
        )
        args.func(args)
        with ZipFile(dest) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def graph_difference(self, edit=lambda x: x, tags="\tcs:Z::2", threshold=1):
        from zipfile import ZipFile

        q, t, src, graph, dest = [
            self.root / f
            for f in ("q.gfa", "t.gfa", "data.paf", "graph.zip", "result.zip")
        ]
        q.write_text("S\tq\t*\tLN:i:6\n")
        t.write_text("S\tt\t*\tLN:i:6\n")
        data = (
            "# comment\nq\t6\t0\t1\t+\tt\t6\t0\t1\t1\t1\t0\n\nq\t6\t1\t3\t-\tt\t6\t1\t3\t2\t2\t42"
            + tags
            + "\n"
        )
        src.write_text(data)
        args = command_parser("gfa-view").parse_args(
            [
                "--input",
                str(q),
                "--reference",
                str(t),
                "--alignments",
                str(src),
                "--min-mapq",
                str(threshold),
                "-o",
                str(graph),
            ]
        )
        args.func(args)
        src.write_text(edit(data))
        args = command_parser("paf-differences").parse_args(
            [
                "--input",
                str(src),
                "--graph-report",
                str(graph),
                "--report",
                "-o",
                str(dest),
            ]
        )
        args.func(args)
        with ZipFile(dest) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_paf_overview_overlap(self):
        data = (
            "q\t20\t0\t5\t+\tt\t20\t0\t5\t5\t5\t60\tcs:Z::5\n"
            "q\t20\t2\t7\t-\tt\t20\t4\t9\t5\t5\t60\tcs:Z::5\n"
            "q\t20\t1\t3\t+\tt\t20\t1\t3\t2\t2\t60\tcs:Z::2\n"
        )
        rows = self.difference_report(data)["overview.tsv"].splitlines()
        self.assertEqual(rows[1], "target\tt\t3\t1\t0\t3\t9\t9\t0\t0\t0\t0")
        self.assertEqual(rows[2], "query\tq\t3\t1\t0\t3\t7\t7\t0\t0\t0\t0")

    def test_paf_overview_events(self):
        rows = self.difference_report(DATA["paf-differences"][0] * 2)["overview.tsv"]
        self.assertEqual(rows.count("\t2\t2\t2\t0\n"), 2)

    def test_paf_overview_unknown(self):
        rows = self.graph_difference(tags="")["overview.tsv"].splitlines()
        self.assertEqual(rows[1], "target\tt\t1\t1\t1\t0\t2\t0" + "\t" * 4)

    def test_paf_overview_partial(self):
        rows = self.graph_difference(threshold=0)["overview.tsv"].splitlines()
        self.assertEqual(rows[2], "query\tq\t2\t1\t1\t1\t3\t2\t0\t0\t0\t0")

    def test_paf_graph_exact(self):
        result = self.graph_difference()
        self.assertEqual(
            result["selection.tsv"].splitlines()[1:],
            ["2\tq\tt\tmapq\t\tfiltered", "4\tq\tt\tkept\t1\tdecoded"],
        )
        self.assertTrue(result["alignments.tsv"].endswith("\t2\t0\t0\t0\t0\t0\n"))

    def test_paf_graph_missing(self):
        result = self.graph_difference(tags="")
        self.assertIn("missing_cs", result["selection.tsv"])
        self.assertTrue(result["alignments.tsv"].endswith("42" + "\t" * 6 + "\n"))

    def test_paf_graph_empty(self):
        result = self.graph_difference(threshold=60)
        self.assertEqual(len(result["overview.tsv"].splitlines()), 1)
        self.assertEqual(len(result["alignments.tsv"].splitlines()), 1)
        self.assertEqual(result["selection.tsv"].count("filtered"), 2)

    def test_paf_graph_mismatch(self):
        with self.assertRaisesRegex(SystemExit, "does not match"):
            self.graph_difference(lambda s: s.replace("42", "41"))

    def test_paf_graph_length(self):
        with self.assertRaisesRegex(SystemExit, "does not match"):
            self.graph_difference(lambda s: s.replace("q\t6", "q\t7"))

    def test_paf_graph_truncated(self):
        with self.assertRaisesRegex(SystemExit, "Extra graph"):
            self.graph_difference(lambda s: s.split("\n\n")[0])

    def test_paf_graph_extra(self):
        with self.assertRaisesRegex(SystemExit, "Missing graph"):
            self.graph_difference(lambda s: s + s)

    def test_paf_graph_bad_tag(self):
        with self.assertRaisesRegex(SystemExit, "Expected a cs"):
            self.graph_difference(tags="\tcs:i:1")

    def fimo_report(self, data=DATA["fimo-summary"][0], other=None):
        import gzip
        from zipfile import ZipFile

        src = self.root / "a.tsv.gz"
        src.write_bytes(gzip.compress(data.encode()))
        out = self.root / "out.zip"
        opts = ["--input", str(src), "--report", "-o", str(out)]
        if other is not None:
            b = self.root / "b.tsv"
            b.write_text(other)
            opts.extend(["--other", str(b)])
        args = command_parser("fimo-summary").parse_args(opts)
        args.func(args)
        with ZipFile(out) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_fimo_single(self):
        t = self.fimo_report()
        self.assertNotIn("comparison.tsv", t)
        self.assertEqual(t["summary.tsv"].splitlines()[1], "A\t2\t1\t0.01")
        self.assertEqual(t["counts.tsv"].splitlines()[1], "A\tA\t2\t1\t0.01\t0\t")

    def test_fimo_compare(self):
        t = self.fimo_report(
            other="sequence_name\tmotif_id\tp-value\tq-value\nx\tA\t0\t0.3\ny\tA\t1\t.\nz\tB\t0.3\tNA\n"
        )
        self.assertEqual(
            t["comparison.tsv"].splitlines()[1:],
            ["A\tboth\t2\t2\t1\t0\t1\t0", "B\tB_only\t0\t1\t0\t0\t1\t1"],
        )
        self.assertIn("A\tB\t2\t2\t0.0\t1\t0.3", t["counts.tsv"])

    def test_fimo_empty(self):
        t = self.fimo_report(other="motif_id\tsequence_name\tp-value\n")
        self.assertIn("A\tA_only\t2\t0\t0\t1\t0\t-2", t["comparison.tsv"])

    def test_fimo_privacy(self):
        t = self.fimo_report(
            "motif_id\tsequence_name\tp-value\tmatched_sequence\n</script>\tprivate-name\t1\tprivate-value\n"
        )
        self.assertEqual(t["index.html"].count("</script>"), 1)
        self.assertNotIn("private-", "".join(t.values()))

    def test_fimo_invalid(self):
        for q in ["NaN", "inf", "1.2", "-1", "bad"]:
            with self.subTest(q=q), self.assertRaises(SystemExit):
                self.fimo_report(
                    "motif_id\tsequence_name\tp-value\tq-value\nA\tx\t0.1\t" + q + "\n"
                )
            self.assertFalse((self.root / "out.zip").exists())

    def test_fimo_duplicate(self):
        with self.assertRaisesRegex(SystemExit, "unique"):
            self.fimo_report("motif_id\tsequence_name\tp-value\tp-value\n")

    def test_fimo_bubble(self):
        self.fimo_report()
        for ext in ["svg", "html"]:
            out = self.root / ("bubble." + ext)
            args = command_parser("bubble-filter").parse_args(
                ["--input", str(self.root / "out.zip"), "-o", str(out)]
                + (["--interactive"] if ext == "html" else [])
            )
            args.func(args)
            self.assertIn("0.01", out.read_text())

    def test_fimo_requires_report(self):
        args = command_parser("fimo-summary").parse_args(
            [
                "--input",
                str(self.root / "fimo-summary.txt"),
                "--other",
                str(self.root / "map.tsv"),
                "-o",
                str(self.root / "out.tsv"),
            ]
        )
        with self.assertRaisesRegex(SystemExit, "requires --report"):
            args.func(args)

    def test_paf_reverse(self):
        t = self.difference_report(DATA["paf-differences"][0].replace("\t+\t", "\t-\t"))
        self.assertEqual(
            t["differences.tsv"].splitlines()[1:],
            [
                "1\tt\t7\t8\tq\t7\t8\t-\tsubstitution\t1",
                "1\tt\t8\t8\tq\t5\t7\t-\tinsertion\t2",
                "1\tt\t10\t11\tq\t3\t3\t-\tdeletion\t1",
            ],
        )
        self.assertIn("\t60\t5\t1\t2\t1\t0\t3", t["alignments.tsv"])

    def test_paf_long_skip(self):
        t = self.difference_report(
            "q\t6\t0\t6\t+\tt\t50\t10\t36\t6\t6\t255\tcs:Z:=ACT~gt20ag=GCA\n"
        )
        self.assertEqual(
            t["differences.tsv"].splitlines()[1], "1\tt\t13\t33\tq\t3\t3\t+\tskip\t20"
        )
        self.assertIn("\t255\t6\t0\t0\t0\t20\t1", t["alignments.tsv"])

    def test_paf_exact_escape(self):
        t = self.difference_report(
            "</script>\t2\t0\t2\t-\tt\t2\t0\t2\t2\t2\t60\tcs:Z::2\n"
        )
        self.assertEqual(len(t["differences.tsv"].splitlines()), 1)
        self.assertEqual(t["index.html"].count("</script>"), 1)
        self.assertIn("\\u003c/script>", t["index.html"])

    def test_paf_invalid_cs(self):
        for cs in [
            "",
            "cs:i:1",
            "cs:Z:",
            "cs:Z::0",
            "cs:Z::7",
            "cs:Z::8",
            "cs:Z:*a",
            "cs:Z:~gtag",
            "cs:Z::18446744073709551615",
            "cs:Z::7+t\tcs:Z::7+t",
            "cs:Z::7+!",
        ]:
            with self.subTest(cs=cs), self.assertRaises(SystemExit):
                self.difference_report(
                    DATA["paf-differences"][0].split("cs:")[0] + cs + "\n"
                )
            self.assertFalse((self.root / "report.zip").exists())

    def test_paf_conflicts(self):
        row = DATA["paf-differences"][0]
        for old, new in [
            ("q\t20", "q\t21"),
            ("t\t50", "t\t51"),
            ("\t60\t", "\t256\t"),
            ("\t+\t", "\t?\t"),
            ("\t5\t9\t", "\t10\t9\t"),
        ]:
            with self.subTest(new=new), self.assertRaises(SystemExit):
                self.difference_report(row + row.replace(old, new))
            self.assertFalse((self.root / "report.zip").exists())

    def test_agent_and_results(self):
        self.assertEqual(set(DATA), set(FORMATS))
        plan = validate(
            [{"tool": k, "args": line.split()} for k, line in CASES.items()]
        )
        record = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(record["status"], "completed", record)
        for k, (_, expected) in DATA.items():
            with self.subTest(k=k):
                self.assertIn(
                    expected,
                    (
                        self.root / (k + (".faa" if k == "domain-extract" else ".tsv"))
                    ).read_text(),
                )

    def test_invalid(self):
        for k, line in CASES.items():
            with self.subTest(k=k):
                args = command_parser(k).parse_args(line.split())
                for key in ("input", "output", "mapping", "matches"):
                    if hasattr(args, key):
                        setattr(args, key, str(self.root / getattr(args, key)))
                Path(args.input).write_text("")
                with self.assertRaises(SystemExit):
                    args.func(args)
                self.assertFalse(Path(args.output).exists())

    def hts(self, tool, mode, src, dest):
        return command_parser(tool).parse_args(
            [
                "--input",
                str(self.root / src),
                "--mode",
                mode,
                "-o",
                str(self.root / dest),
            ]
        )

    def test_indexed_options(self):
        from oggi.plugins.rust_suite import sources

        for tool, src in [("sam-flags", "a.sam"), ("vcf-summary", "a.vcf")]:
            args = self.hts(tool, "indexed", src, "ok.zip")
            args.region = "chr_1.2-3:10-10"
            self.assertEqual(sources(args), [str(self.root / src)])
            for region in [
                "c:0-1",
                "c:2-1",
                "c:1-2,b:1-2",
                "-o:1-2",
                "c:1-9223372036854775808",
                "c:1-3\n",
            ]:
                args.region = region
                with self.subTest(region=region), self.assertRaises(ValueError):
                    sources(args)
            args = self.hts(tool, "summary", src, "out.tsv")
            args.region = "c:1-3"
            with self.assertRaises(ValueError):
                sources(args)
            with self.assertRaises(ValueError):
                sources(self.hts(tool, "indexed", src, "out.tsv"))

    def index_stub(
        self,
        *,
        magic="CSI",
        stats="c\\t100\\t1\\t0\\n",
        count="1",
        region="c:1-2",
        record="c",
        warn="",
    ):
        from unittest.mock import patch
        from zipfile import ZipFile

        stub = self.root / "samtools test"
        stub.write_text(f"""#!/bin/sh
set -eu
case "$1" in
sort) printf 'BAM\\001data' ;;
index) printf '{magic}\\001data' >sorted.bam.csi ;;
idxstats) printf '{stats}'; echo '{warn}' >&2 ;;
view) if [ "$2" = "-c" ]; then echo {count}; else printf '@SQ\\tSN:c\\tLN:100\\nr\\t0\\t{record}\\t1\\t60\\t1M\\t*\\t0\\t0\\tA\\t!\\n'; fi ;;
*) exit 2 ;;
esac
""")
        stub.chmod(0o700)
        (self.root / "a.sam").write_text(DATA["sam-flags"][0])
        args = self.hts("sam-flags", "indexed", "a.sam", "indexed.zip")
        args.region = region
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(stub)):
            args.func(args)
        with ZipFile(args.output) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_indexed_package(self):
        files = self.index_stub()
        self.assertEqual(
            set(files),
            {"counts.tsv", "summary.tsv", "region.sam", "sorted.bam", "sorted.bam.csi"},
        )
        self.assertIn(b"1\tc:1-2\t1", files["summary.tsv"])

    def test_indexed_without_subset(self):
        files = self.index_stub(region="")
        self.assertNotIn("region.sam", files)
        self.assertIn(b"1\t\tNA", files["summary.tsv"])

    def test_indexed_broken_index(self):
        for options in [
            {"magic": "BAI"},
            {"warn": "reverting to slow method"},
            {"count": "2"},
            {"stats": "c\\t100\\t1\\t0\\nc\\t100\\t0\\t0\\n"},
            {"stats": "bad"},
        ]:
            with self.subTest(options=options), self.assertRaises(SystemExit):
                self.index_stub(**options)
            self.assertFalse((self.root / "indexed.zip").exists())

    def test_indexed_invalid_region(self):
        for options in [
            {"region": "missing:1-2"},
            {"region": "c:1-101"},
            {"record": "other"},
        ]:
            with self.subTest(options=options), self.assertRaises(SystemExit):
                self.index_stub(**options)
            self.assertFalse((self.root / "indexed.zip").exists())

    def test_hts_filter_options(self):
        from oggi.plugins.rust_suite import sources

        args = self.hts("vcf-summary", "filter", "a.vcf", "out.vcf")
        self.assertEqual(sources(args), [args.input])
        args.filter_status = "any"
        for value in [-1, -2, float("inf"), float("nan")]:
            args.min_qual = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                sources(args)
        args.min_qual = 0
        self.assertEqual(sources(args), [args.input])
        args.mode = "vcf"
        with self.assertRaises(ValueError):
            sources(args)

    def test_hts_markdup_contract(self):
        from oggi.plugins.rust_suite import sources

        args = self.hts("sam-flags", "markdup", "a.bam", "out.zip")
        args.region = "c:9-9"
        self.assertEqual(sources(args), [args.input])
        args.output = "out.bam"
        with self.assertRaises(ValueError):
            sources(args)

    def test_hts_contract(self):
        from oggi.plugins.rust_suite import sources

        for tool, src, ops in [
            (
                "sam-flags",
                "a.sam",
                {"sam": "sam", "bam": "bam", "sort": "bam", "flagstat": "tsv"},
            ),
            (
                "vcf-summary",
                "a.bcf",
                {
                    "vcf": "vcf",
                    "vcf.gz": "vcf.gz",
                    "bcf": "bcf",
                    "sort": "bcf",
                    "stats": "txt",
                },
            ),
        ]:
            for mode, ext in ops.items():
                with self.subTest(tool=tool, mode=mode):
                    self.assertEqual(
                        sources(self.hts(tool, mode, src, "out." + ext)),
                        [str(self.root / src)],
                    )
                    with self.assertRaises(ValueError):
                        sources(self.hts(tool, mode, src, "out.zip"))
                    with self.assertRaises(ValueError):
                        sources(self.hts(tool, mode, "a.cram", "out." + ext))

    def test_hts_missing_backend(self):
        from unittest.mock import patch

        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            for tool, mode, src, dest in [
                ("sam-flags", "flagstat", "a.sam", "a.tsv"),
                ("vcf-summary", "stats", "a.vcf", "a.txt"),
            ]:
                (self.root / src).write_text(DATA[tool][0])
                args = self.hts(tool, mode, src, dest)
                with self.assertRaisesRegex(SystemExit, "requires local"):
                    args.func(args)
                self.assertFalse((self.root / dest).exists())

    def test_hts_backend_failure(self):
        from unittest.mock import patch

        stub = self.root / "tool"
        (self.root / "a.sam").write_text(DATA["sam-flags"][0])
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(stub)):
            args = self.hts("sam-flags", "flagstat", "a.sam", "a.tsv")
            for body in [
                "echo failed; exit 1",
                "echo garbage",
                r'printf "1\t0\ttotal\n"; echo "[W::bgzf_read_block] EOF marker is absent" >&2',
            ]:
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o700)
                with self.assertRaises(SystemExit):
                    args.func(args)
                self.assertFalse((self.root / "a.tsv").exists())

    def test_hts_local_formats(self):
        from unittest.mock import patch

        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value="/not/a/backend"
        ):
            for tool, mode, src, dest, data in [
                ("sam-flags", "bam", "a.sam", "a.bam", b"CRAM"),
                ("vcf-summary", "stats", "a.vcf", "a.txt", b"@HD\tVN:1.6\n"),
            ]:
                (self.root / src).write_bytes(data)
                args = self.hts(tool, mode, src, dest)
                with self.assertRaisesRegex(SystemExit, "Unexpected file format"):
                    args.func(args)
                self.assertFalse((self.root / dest).exists())

    def remote(self, script, ids="p00533\nP00533\n", compact=False, architecture=False):
        from unittest.mock import patch

        exe = self.root / "curl"
        exe.write_text("#!/bin/sh\nset -eu\nfor url do :; done\n" + script + "\n")
        exe.chmod(0o700)
        src = self.root / "ids.txt"
        src.write_text(ids)
        tool = "annotation-lookup" if compact else "interpro-table"
        dest = self.root / ("notes.tsv" if compact else "report.zip")
        extra = [] if compact else ["--database", "smart"]
        if architecture:
            extra.append("--architecture")
        args = command_parser(tool).parse_args(
            ["--input", str(src), *extra, "--fetch", "-o", str(dest)]
        )
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(exe)):
            args.func(args)
        return dest

    @staticmethod
    def page(entry="SM00123", count=1, nxt=None, end=7, protein="p00533"):
        import json
        import shlex

        data = {
            "count": count,
            "next": nxt,
            "results": [
                {
                    "metadata": {
                        "accession": entry,
                        "source_database": "smart",
                        "type": "domain",
                        "name": "Example",
                        "integrated": "IPR000001",
                    },
                    "proteins": [
                        {
                            "accession": protein,
                            "protein_length": 8,
                            "entry_protein_locations": [
                                {
                                    "fragments": [
                                        {"start": 1, "end": 2},
                                        {"start": 5, "end": end},
                                    ]
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        return "printf '%s\\n200' " + shlex.quote(json.dumps(data))

    def test_interpro_pages(self):
        from zipfile import ZipFile

        first = self.page(
            count=2,
            nxt="https://www.ebi.ac.uk/interpro/api/entry/smart/protein/uniprot/P00533/?cursor=test",
        )
        second = self.page(entry="SM00456", count=2)
        with ZipFile(
            self.remote(
                f'case "$url" in *cursor=test) {second};; *page_size=200) {first};; *) exit 2;; esac'
            )
        ) as z:
            self.assertEqual(len(z.namelist()), 5)
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1:],
                [b"P00533\tsmart\tmatched\t2\t2\t4"],
            )
            self.assertEqual(len(z.read("matches.tsv").splitlines()), 5)
            self.assertIn(b"\t1\t2\t5\t7\t8", z.read("matches.tsv"))

    def test_interpro_no_match(self):
        from zipfile import ZipFile

        with ZipFile(self.remote(r"printf '\n204'")) as z:
            self.assertIn(b"no_match\t0\t0\t0", z.read("summary.tsv"))
        self.assertEqual(
            self.remote(
                r"printf '\n204'", ids="A0A123B4C5\n", compact=True
            ).read_text(),
            "id\tannotation\nA0A123B4C5\t\n",
        )

    def test_interpro_invalid_response(self):
        for script in [
            self.page(count=2),
            self.page(nxt="https://example.org/"),
            self.page(protein="P69905"),
            self.page(end=9),
            self.page(entry="IPR00123"),
            r"printf '\n429'",
            r"printf 'broken\n200'",
            "exit 1",
        ]:
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.remote(script)
            self.assertFalse((self.root / "report.zip").exists())

    def test_interpro_invalid_input_before_transfer(self):
        import shlex

        marker = self.root / "requested"
        for ids in [
            "P00533\n>FASTA\n",
            "P00533\nP00533/other\n",
            "P00533-2\n",
            "".join(f"P{i:05}\n" for i in range(101)),
        ]:
            with self.assertRaises(SystemExit):
                self.remote("touch " + shlex.quote(str(marker)), ids)
            self.assertFalse(marker.exists())

    def test_interpro_explicit_fetch(self):
        from oggi.plugins.rust_suite import sources

        for tool, args in [
            ("interpro-table", "--database smart -o a.zip"),
            ("interpro-table", "--fetch -o a.zip"),
            ("interpro-table", "--database smart --fetch -o a.tsv"),
            ("annotation-lookup", "-o a.tsv"),
            ("annotation-lookup", "--mapping m.tsv --fetch -o a.tsv"),
        ]:
            with self.assertRaises(ValueError):
                sources(
                    command_parser(tool).parse_args(
                        ["--input", "ids.txt", *args.split()]
                    )
                )

    def test_annotation_reuse_blank_rows(self):
        src = self.root / "ids.txt"
        src.write_text("A\nB\n")
        mapping = self.root / "cached.tsv"
        mapping.write_text("id\tannotation\nA\t\nB\t\nB\tknown\n")
        dest = self.root / "local.tsv"
        args = command_parser("annotation-lookup").parse_args(
            ["--input", str(src), "--mapping", str(mapping), "-o", str(dest)]
        )
        args.func(args)
        self.assertEqual(dest.read_text(), "id\tannotation\nA\t\nB\tknown\n")

    def architecture(self, src, *extra):
        from zipfile import ZipFile

        dest = self.root / "arch.zip"
        args = command_parser("interpro-table").parse_args(
            ["--input", str(src), "--architecture", *extra, "-o", str(dest)]
        )
        args.func(args)
        with ZipFile(dest) as z:
            return {f: z.read(f).decode() for f in z.namelist()}

    def test_architecture_scan(self):
        src = self.root / "scan.tsv"
        line = "A\tmd5\t10\tSMART\tSM1\t</script><img>\t1\t5\t1\tT\tdate\tIPR1\tItem\n"
        src.write_text(line * 2 + line.replace("1\t5", "4\t8"))
        files = self.architecture(src)
        self.assertIn("A\tsmart\tmatched\t10\t8\t0.8\t1", files["coverage.tsv"])
        self.assertIn("A\tsmart\tmatched\t1\t2\t2", files["summary.tsv"])
        self.assertNotIn("</script><img>", files["architecture.html"])
        self.assertIn("A\t8\t\t\t\t\t\t\n", files["comparison.tsv"])

    def test_architecture_fragments(self):
        from zipfile import ZipFile

        src = self.remote(self.page(), architecture=True)
        files = self.architecture(src)
        self.assertIn("P00533\tsmart\tmatched\t8\t5\t0.625\t2", files["coverage.tsv"])
        with ZipFile(src) as z:
            self.assertEqual(
                z.read("architecture.html").decode(), files["architecture.html"]
            )

    def test_architecture_merge(self):
        from zipfile import ZipFile

        src = self.remote(self.page())
        second = self.root / "second.zip"
        with ZipFile(second, "w") as out, ZipFile(src) as z:
            for name in ["matches.tsv", "summary.tsv"]:
                out.writestr(
                    name,
                    z.read(name)
                    .replace(b"smart", b"interpro")
                    .replace(b"\t5\t7\t8", b"\t4\t6\t8"),
                )
        files = self.architecture(src, "--compare-report", str(second))
        self.assertIn("P00533\t5\t5\t4\t1\t1\t6\t", files["comparison.tsv"])

    def test_architecture_no_match(self):
        src = self.remote("printf '\\n204'", architecture=True)
        files = self.architecture(src)
        self.assertIn("P00533\tsmart\tno_match\t\t0\t\t0", files["coverage.tsv"])

    def test_architecture_inconsistent(self):
        from zipfile import ZipFile

        src = self.remote(self.page())
        with self.assertRaises(SystemExit):
            self.architecture(src, "--compare-report", str(src))
        for old, new in [
            (b"\t5\t7\t8", b"\t5\t7\t9"),
            (b"\t2\t5\t7", b"\t3\t5\t7"),
            (b"matched\t1", b"matched\t2"),
        ]:
            invalid = self.root / "invalid.zip"
            with ZipFile(invalid, "w") as out, ZipFile(src) as z:
                for f in ("matches.tsv", "summary.tsv"):
                    out.writestr(f, z.read(f).replace(old, new))
            with self.assertRaises(SystemExit):
                self.architecture(invalid)
            self.assertFalse((self.root / "arch.zip").exists())

    def test_architecture_invalid_scan(self):
        src = self.root / "scan.tsv"
        for row in [
            "",
            "Q\ta\t10\tSMART\tX\tdesc\t1\t11\t1\tT\tdate",
            "Q\ta\t10\tSMART\tX\tdesc\t0\t5\t1\tT\tdate",
        ]:
            src.write_text(row)
            with self.assertRaises(SystemExit):
                self.architecture(src)

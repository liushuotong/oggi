import gzip
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

GRAPH = "S\ta\t*\nS\tb\t*\nS\tc\t*\nL\ta\t+\tb\t-\t0M\nL\tb\t+\tc\t+\t2M\n"


@unittest.skipUnless(executable(), "requires Rust")
class Routes(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "路径.gfa.gz"
        self.out = self.src.with_suffix(".zip")

    def run_graph(self, data, review=True):
        self.src.write_bytes(gzip.compress((GRAPH + data).encode()))
        args = command_parser("gfa-view").parse_args(
            ["--input", str(self.src), "-o", str(self.out)]
            + (["--paths"] if review else [])
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {name: z.read(name).decode() for name in z.namelist()}

    def test_containment_forward_reference(self):
        result = self.run_graph("C\td\t-\ta\t+\t110\t100M\tID:Z:private\nS\td\t*\tLN:i:500\n")
        self.assertEqual(result["containment.tsv"].splitlines()[1],
                         "6\td\t-\ta\t+\t110\t100M\t2\t1\tok")
        self.assertNotIn("private", result["containment.html"])
        self.assertIn("containment.html", result["index.html"])
        self.assertIn("containment.html", result["paths.html"])
        self.assertEqual(len(result["components.tsv"].splitlines()), 3)

    def test_containment_bounds(self):
        result = self.run_graph(
            "S\td\t*\tLN:i:8\nC\td\t+\ta\t+\t7\t*\nC\td\t+\tb\t-\t8\t*\n"
            "C\ta\t-\tb\t+\t0\t*\nC\tx\t+\ty\t-\t1\t*\nC\td\t+\ty\t+\t9\t*\n")
        statuses = [r.split("\t")[-1] for r in result["containment.tsv"].splitlines()[1:]]
        self.assertEqual(statuses, ["ok", "outside_container", "unknown_length",
                                   "missing_container,missing_contained",
                                   "outside_container,missing_contained"])

    def test_containment_escaped(self):
        result = self.run_graph("C\t</script>\t-\tb\t+\t18446744073709551615\t*\n")
        self.assertEqual(result["containment.html"].count("</script>"), 1)
        self.assertIn('"18446744073709551615"', result["containment.html"])

    def test_containment_bad(self):
        for row in ("C", "C\ta\t?\tb\t+\t1\t*", "C\ta\t+\tb\t-\t-1\t*",
                    "C\ta\t+\tb\t-\t0\t2Q", "C\ta\t+\tb\t+\t18446744073709551616\t*"):
            with self.subTest(row=row), self.assertRaisesRegex(SystemExit, "line 6"):
                self.run_graph(row + "\n")
            self.assertFalse(self.out.exists())

    def test_containment_opt_in(self):
        result = self.run_graph("C\ta\t+\tb\t+\t0\t*\n", review=False)
        self.assertNotIn("containment.tsv", result)
        self.assertNotIn("containment.html", result["index.html"])

    def test_gfa_reverse(self):
        d = self.run_graph("P\tp\tc-;b+,a-\t-4J,0M\nJ\tb\t-\tc\t+\t-4\n")
        self.assertEqual(
            d["paths.tsv"].splitlines()[1].split("\t")[7:],
            ["3", "1", "1", "0", "0", "0"],
        )
        self.assertEqual(d["steps.tsv"].count("\tok\n"), 2)
        self.assertIn("7\tb\t-\tc\t+\t-4", d["jumps.tsv"])

    def test_gfa_walk(self):
        d = self.run_graph("W\ts\t1\tchr\t0\t30\t>a<b\nW\ts\t0\tchr\t*\t*\t>b>c>a\n")
        self.assertEqual(
            [r.split("\t")[-1] for r in d["steps.tsv"].splitlines()[1:]],
            ["start", "ok", "start", "conflict", "missing"],
        )

    def test_gfa_loop(self):
        d = self.run_graph(
            "J\ta\t+\ta\t+\t*\nP\t</script>\ta+;a+;a+\t.,3J\nP\tq\ta+,b-\t*\n"
        )
        self.assertEqual(d["paths.html"].count("</script>"), 1)
        self.assertIn("\\u003c/script>", d["paths.html"])
        self.assertIn("\tunknown\n", d["steps.tsv"])
        self.assertIn("\tpresent\n", d["steps.tsv"])

    def test_gfa_empty_review(self):
        self.assertEqual(len(self.run_graph("")["paths.tsv"].splitlines()), 1)
        self.out.unlink()
        self.assertEqual(len(self.run_graph("P\tx\tinvalid\t*\n", False)), 4)

    def test_gfa_invalid(self):
        for row in [
            "P\tp\ta+,b-\t1M,2M",
            "P\tp\ta+,b-,a+\t0M",
            "P\tp\ta+;b-\t1M",
            "P\tp\ta+,x-\t*",
            "P\ta\ta+\t*",
            "P\tp\ta+\t*\nP\tp\tb-\t*",
            "W\ts\t0\tc\t4\t2\t>a",
            "W\ts\t0\tc\t0\t2\t>",
            "J\ta\t+\tx\t+\t*",
            "J\ta\t+\tb\t+\tbad",
            "P\tp\t" + "a+," * 100000 + "a+\t*",
        ]:
            with self.subTest(row=row[:32]), self.assertRaises(SystemExit):
                self.run_graph(row + "\n")
            self.assertFalse(self.out.exists())

    def compare(self, rows, *opts):
        self.src.write_bytes(gzip.compress(GRAPH.encode()))
        ref = self.src.parent / "ref.gfa"
        ref.write_text("S\tx\t*\tLN:i:20\nS\t</script>\t*\n")
        paf = self.src.parent / "pairs.paf.gz"
        paf.write_bytes(gzip.compress(rows.encode()))
        args = command_parser("gfa-view").parse_args(
            [
                "--input",
                str(self.src),
                "--reference",
                str(ref),
                "--alignments",
                str(paf),
                "-o",
                str(self.out),
                *opts,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {name: z.read(name).decode() for name in z.namelist()}

    def test_gfa_compare_overlap(self):
        files = self.compare(
            "a\t10\t0\t6\t+\tx\t20\t1\t7\t6\t6\t40\na\t10\t4\t9\t-\tx\t20\t10\t15\t4\t5\t255\n",
            "--paths",
        )
        self.assertIn("query\ta\t1\t10\tpaf\t2\t9\t0.9", files["coverage.tsv"])
        self.assertIn("reference\tx\t1\t20\tgfa\t2\t11\t0.55", files["coverage.tsv"])
        self.assertIn("reference/paths.html", files)
        self.assertIn("../compare.html", files["reference/index.html"])
        self.assertEqual(files["compare.html"].count("</script>"), 1)

    def test_gfa_compare_filters(self):
        data = "".join(
            f"a\t10\t0\t5\t+\tx\t20\t0\t5\t{m}\t{n}\t{q}\n"
            for m, n, q in [(5, 5, 255), (5, 5, 19), (4, 5, 20), (3, 5, 30), (4, 4, 40)]
        )
        files = self.compare(
            data, "--min-block", "5", "--min-mapq", "20", "--min-identity", "0.8"
        )
        self.assertEqual(
            [r.split("\t")[-1] for r in files["alignment-audit.tsv"].splitlines()[1:]],
            ["unknown_mapq", "mapq", "kept", "identity", "short"],
        )
        self.assertIn("jumpToSegment", files["index.html"])

    def test_gfa_compare_empty(self):
        files = self.compare(
            "a\t10\t0\t6\t+\tx\t20\t1\t7\t6\t6\t40\n", "--min-block", "7"
        )
        self.assertIn("query\ta\t1\t10\tpaf\t0\t0\t0.0", files["coverage.tsv"])
        self.assertIn("query\tb\t1\t\tunknown\t0\t0\t\n", files["coverage.tsv"])

    def test_gfa_compare_invalid(self):
        good = "a\t10\t0\t6\t+\tx\t20\t1\t7\t6\t6\t40\n"
        for row in [
            "",
            "bad",
            good.replace("20", "18"),
            good.replace("40", "256"),
            good.replace("+", "?"),
            good.replace("x", "z"),
            good + good.replace("10", "11"),
            good.replace("0\t6", "0\t0"),
            good.replace("6\t6\t40", "7\t6\t40"),
        ]:
            with self.assertRaises(SystemExit):
                self.compare(row)
            self.assertFalse(self.out.exists())

    def test_gfa_compare_requires_pair(self):
        self.src.write_bytes(gzip.compress(GRAPH.encode()))
        for opts in [
            ["--reference", str(self.src)],
            ["--alignments", str(self.src)],
            ["--min-mapq", "10"],
        ]:
            args = command_parser("gfa-view").parse_args(
                ["--input", str(self.src), "-o", str(self.out), *opts]
            )
            with self.assertRaises(SystemExit):
                args.func(args)


    def version2(self, records, review=True, header=True):
        src = self.src if header else self.src.with_name("input.gfa2.gz")
        src.write_bytes(gzip.compress((("H\tVN:Z:2.0\n" if header else "") + records).encode()))
        self.out.unlink(missing_ok=True)
        args = command_parser("gfa-view").parse_args(
            ["--input", str(src), "--topology", "-o", str(self.out)] + (["--paths"] if review else []))
        args.func(args)
        with ZipFile(self.out) as z:
            return {name: z.read(name).decode() for name in z.namelist()}

    def test_gfa2_forward(self):
        d = self.version2("E\te\ta+\tb-\t3\t5$\t0\t2\t2M\nS\ta\t5\t*\nS\tb\t7\t*\n")
        self.assertIn("a\t+\tb\t-\t2M", d["links.tsv"])
        self.assertIn("2\tE\te\ta+\tb-\t3 5$ 0 2 2M\tok", d["gfa2.tsv"])
        self.assertIn("gfa2.html", d["index.html"])
        self.assertNotIn("paths.html", d)
        self.assertEqual(len(d["components.tsv"].splitlines()), 2)

    def test_gfa2_gaps(self):
        d = self.version2("S\ta\t10\t*\nS\tb\t20\t*\nG\t*\ta-\tb+\t-4\t*\n", header=False)
        self.assertEqual(len(d["components.tsv"].splitlines()), 3)
        self.assertEqual(len(d["links.tsv"].splitlines()), 1)
        self.assertIn("-4 *", d["gfa2.tsv"])

    def test_gfa2_groups(self):
        text = "O\tq\ta+ u-\nU\tu\ta absent\nS\ta\t10\t*\n"
        d = self.version2(text)
        self.assertIn("a+ u-\tok", d["gfa2.tsv"])
        self.assertIn("a absent\tmissing_reference", d["gfa2.tsv"])
        self.assertEqual(self.version2(text, False)["gfa2.tsv"].count("not_checked"), 2)

    def test_gfa2_fragment(self):
        d = self.version2("S\ta\t100\tPRIVATE\tZZ:Z:secret\nF\ta\tout-\t0\t7$\t0\t7$\t7M\n")
        self.assertIn("a\t100\t", d["segments.tsv"])
        self.assertIn("out-", d["gfa2.tsv"])
        for token in ("PRIVATE", "secret"):
            self.assertNotIn(token, "".join(d.values()))

    def test_gfa2_shared_namespace(self):
        for extra in ["U\ta\ta", "G\ta\ta+\ta-\t0\t*", "O\tu\ta+\nU\tu\ta",
                      "H\tVN:Z:1.0", "L\ta\t+\ta\t-\t0M"]:
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.version2("S\ta\t7\t*\n" + extra)
            self.assertFalse(self.out.exists())

    def test_gfa2_ranges(self):
        for extra in ["0\t7", "1$\t3", "0\t8$", "2\t1", "1\t-3"]:
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.version2("S\ta\t7\t*\nE\t*\ta+\ta-\t" + extra + "\t0\t2\t*")
            self.assertFalse(self.out.exists())

    def test_gfa2_bad_references(self):
        for extra in ["F\tu\ta+\t0\t1\t0\t2\t*", "G\t*\ta\ta+\t0\t*",
                      "E\t*\ta+\tb-\t0\t2\t0\t2\t*", "O\tu\ta", "U\tu\t",
                      "E\t*\ta+\ta-\t0\t2\t0\t2\tbogus"]:
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.version2("S\ta\t7\t*\n"+extra)
            self.assertFalse(self.out.exists())

    def test_gfa2_escape(self):
        d = self.version2("S\t</script>\t7\t*\nE\t*\t</script>+\t</script>-\t0\t2\t1\t3\t1,2\n")
        for name in ("gfa2.html", "index.html"):
            self.assertEqual(d[name].count("</script>"), 1)
            self.assertIn("\\u003c/script>", d[name])


@unittest.skipUnless(executable(), "requires Rust")
class LengthInputs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "report.zip"
        self.fa = ">q private text\r\nNNNN\r\nnn\r\n>r\r\nNNN\r\n>s\r\nN"
        self.fai = "q\t6\t17\t4\t6\nr\t3\t31\t3\t5\ns\t1\t40\t1\t1\n"

    def call(self, name, data, *opts):
        src = self.root / name
        src.write_bytes(
            gzip.compress(data.encode()) if name.endswith(".gz") else data.encode()
        )
        args = command_parser("gfa-view").parse_args(
            ["--input", str(src), "-o", str(self.out), *opts]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def reject(self, *args):
        with self.assertRaises(SystemExit):
            self.call(*args)
        self.assertFalse(self.out.exists())

    def test_stats(self):
        z = self.call("input.FASTA.gz", self.fa)
        self.assertIn("fasta\t3\t10\t1\t6\t6\t1\t3\t2", z["length-summary.tsv"])
        for content in z.values():
            self.assertNotIn("private", content)
            self.assertNotIn("NNNN", content)

    def test_index(self):
        fa = self.call("a.fa", self.fa)
        self.out.unlink()
        idx = self.call("a.fa.fai.gz", self.fai)
        for f in ["lengths.tsv", "segments.tsv"]:
            self.assertEqual(fa[f], idx[f])

    def test_sort(self):
        z = self.call("a.fna", ">x\nN\n>b\nNN\n>a\nNN")
        self.assertEqual(
            z["lengths.tsv"].splitlines()[1:],
            ["1\tb\t2\t2\t2", "2\ta\t2\t4\t3", "3\tx\t1\t5\t1"],
        )

    def test_escape(self):
        page = self.call("a.fas", "></script>\nNN")["index.html"]
        self.assertIn("\\u003c/script>", page)
        self.assertNotIn('["</script>', page)

    def test_bad_fasta(self):
        for raw in [
            "",
            "N",
            ">q\n",
            " >q\nN",
            ">q\n>r\nN",
            ">q\nN\n>q x\nN",
            ">\nN",
            ">q\nN-",
            " >q\nN1",
        ]:
            self.reject("input.fa", raw)

    def test_bad_index(self):
        for raw in [
            "",
            "x\t1",
            "x\t9\t2\t8\t8",
            "x\t1\t3\t1\t2\t6",
            "x\t4\t3\t5\t6",
            "a\t8\t5\t8\t9\nb\t4\t9\t4\t5",
            "q\t5\t18446744073709551615\t5\t6",
            "a\t1\t5\t1\t2\na\t1\t15\t1\t2",
        ]:
            self.reject("input.fai", raw)

    def test_path_options(self):
        self.reject("q.fa", self.fa, "--paths")
        self.reject("q.fa", self.fa, *self.opts("x.fai", "t\t10\t4\t10\t11"), "--paths")

    def opts(self, name, data):
        ref = self.root / name
        ref.write_text(data)
        paf = self.root / "hits.paf"
        paf.write_text("q\t6\t0\t5\t-\tt\t10\t2\t7\t5\t5\t60\n")
        return ["--reference", str(ref), "--alignments", str(paf)]

    def test_mixed(self):
        z = self.call(
            "q.fa", self.fa, *self.opts("x.gfa", "S\tt\t*\tLN:i:10\n"), "--paths"
        )
        self.assertIn("reference/paths.tsv", z)
        self.assertNotIn("paths.tsv", z)
        self.assertIn("q\t1\t6\tfasta\t1\t5", z["coverage.tsv"])
        self.assertIn("t\t1\t10\tgfa\t1\t5", z["coverage.tsv"])

    def test_reverse_mixed(self):
        z = self.call(
            "q.gfa", "S\tq\t*\n", *self.opts("x.fai", "t\t10\t4\t10\t11"), "--paths"
        )
        self.assertIn("paths.tsv", z)
        self.assertNotIn("reference/paths.tsv", z)
        self.assertIn("q\t1\t6\tpaf\t1\t5", z["coverage.tsv"])
        self.assertIn("t\t1\t10\tfai\t1\t5", z["coverage.tsv"])

    def test_mismatch(self):
        self.reject(
            "q.fa", self.fa, *self.opts("x.fa", ">t\nNNNN"), "--min-block", "100"
        )

    def test_limit(self):
        self.reject("q.fa", "".join(f">a{i}\nN\n" for i in range(5001)))

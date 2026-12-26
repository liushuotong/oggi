"""Outgroup and set results are independently checked, including tip distances."""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import EXTRA
from oggi.plugins.rust_tables import executable

FILES = {
    "clade.nwk": "((A:1,'B b':2):3,(C:2,D:4):1);\n",
    "supports.nwk": "((A:1,B:2)0.8:1,C:2,(D:1,E:2)0.95:2);\n",
    "family.tsv": "family\tparent\tchild\nX\t1\t2\nY\t7\t5\n",
    "members.tsv": "set\titem\nA\t1\nA\t2\nB\t1\nB\t1\n",
    "a.bed": "c\t0\t4\nc\t3\t6\n",
    "b.bed": "c\t4\t8\n",
    "trim.log": "Input Reads: 20 Surviving: 17 (85%) Dropped: 3 (15%)\nInput Read Pairs: 10 Both Surviving: 5 (50%) Forward Only: 2 (20%) Reverse Only: 2 (20%) Dropped: 1 (10%)\n",
    "packages.txt": "stats\nDESeq2\n",
    "counts.tsv": "id\tA\tB\tC\tD\nX\t1\t3\t4\t6\nY\t0\t0\t2\t2\n",
    "groups.tsv": "sample\tgroup\nB\tfirst\nD\tsecond\nC\tsecond\nA\tfirst\n",
    "title.txt": "星港 09\n",
}
CASES = {
    "tree-root": "--input clade.nwk --outgroup C -o rooted.nwk",
    "tree-support": "--input supports.nwk -o support.tsv",
    "set-similarity": "--input members.tsv -o similarity.tsv",
    "r-packages": "--input packages.txt -o versions.tsv",
    "count-contrast": "--input counts.tsv --groups groups.tsv --reference first -o contrast.zip",
    "valley-post": "--input title.txt --seed 12 -o course.html",
    "tile-survey": "--input title.txt --seed 12 -o stars.html",
}


def fixtures(root):
    for k, v in FILES.items():
        (root / k).write_text(v)


@unittest.skipUnless(executable(), "build oggi-tables first")
class Extra(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="测试 10 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def call(self, key, more=None):
        args = command_parser(key).parse_args(CASES[key].split() + (more or []))
        for attr in ("input", "output", "regions", "groups"):
            if hasattr(args, attr):
                setattr(args, attr, str(self.root / getattr(args, attr)))
        args.func(args)
        return Path(args.output)

    def infer_tree(
        self, script, *extra, data=">A:B desc\nAACC\n>B\nACGT\n>C\nAGCT\n>D\nGGCC\n"
    ):
        (self.root / "aligned.fa").write_text(data)
        tool = self.root / "Fast Tree"
        tool.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        tool.chmod(0o700)
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(tool)):
            return self.call(
                "tree-support",
                ["--input", "aligned.fa", "--model", "gtr", "-o", "out.zip", *extra],
            )

    def test_fasttree_report(self):
        with ZipFile(
            self.infer_tree(
                """test "$*" = "-nopr -seed 1253 -nt -gtr -boot 50 -gamma aligned.fa"
grep -q '^>T1$' aligned.fa
echo '((T1:1,T3:1)0.92:2,T2:1,T4:2);'
echo 'mock log' >&2""",
                "--resamples",
                "50",
                "--gamma",
            )
        ) as z:
            self.assertEqual(z.read("tree.nwk"), b"(('A:B':1,C:1)0.92:2,B:1,D:2);\n")
            self.assertIn(b"0.92", z.read("support.tsv"))
            self.assertIn(b"4\t4\tgtr\t50\ttrue\t1253", z.read("settings.tsv"))
            self.assertIn(b"mock log", z.read("fasttree.log"))

    def test_fasttree_direct(self):
        file = self.infer_tree(
            """test "$*" = "-nopr -seed 1253 -lg -nosupport aligned.fa"
echo '((T1:1,T3:1):2,T2:1,T4:2);'""",
            "--model",
            "lg",
            "--resamples",
            "0",
            "-o",
            "direct.nwk",
        )
        self.assertEqual(file.read_text(), "(('A:B':1,C:1):2,B:1,D:2);\n")

    def test_fasttree_invalid_results(self):
        for script in (
            "exit 1",
            "echo '(T1:1,T2:1,T3:1);'",
            "echo '(T1:1,T1:1,T3:1,T4:1);'",
            "echo '(T1:1,T2:1,T3:1,X:1);'",
            "echo '(T1,T2,T3,T4);'",
            "echo '((T1:1,T2:1)5:1,T3:1,T4:1);'",
        ):
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.infer_tree(script)
            self.assertFalse((self.root / "out.zip").exists())

    def test_fasttree_invalid_inputs(self):
        for text in (
            ">A\nAA\n>B\nCC\n",
            ">A\nAA\n>B\nCC\n>C\nA\n",
            ">A\nAA\n>B\nCC\n>C\n--\n",
            ">A\nAA\n>B\nCC\n>C\nEF\n",
            ">A\nAA\n>B\nCC\n>A\nTT\n",
        ):
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.infer_tree("echo '(T1:1,T2:1,T3:1);'", data=text)
            self.assertFalse((self.root / "out.zip").exists())

    def test_fasttree_options(self):
        for flags in (
            ["--gamma"],
            ["--model", "jc"],
            ["--model", "wag", "--resamples", "-1", "-o", "out.nwk"],
        ):
            with self.assertRaises(SystemExit):
                self.call("tree-support", flags)
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            self.assertRaisesRegex(SystemExit, "Install FastTree"),
        ):
            self.call("tree-support", ["--model", "jc", "-o", "out.nwk"])

    def multi(self, manifest, files):
        z = self.root / "comparisons.zip"
        with ZipFile(z, "w") as f:
            f.writestr("manifest.tsv", "left\tright\tfile\n" + manifest)
            for name, content in files.items():
                f.writestr(name, content)
        args = command_parser("set-similarity").parse_args(
            ["--input", str(z), "--comparisons", "-o", str(self.root / "result.zip")]
        )
        args.func(args)
        return ZipFile(args.output)

    def assembly_run(self, *, files=None, script=None, coords=None):
        stub = self.root / "nucmer"
        stub.write_text(
            "#!/bin/sh\n"
            + (
                script
                or "printf 'a b\\nNUCMER\\n>a b 5 4\\n1 4 4 1 0 0 0\\n0\\n' >pair.delta"
            )
            + "\n"
        )
        stub.chmod(0o700)
        show = self.root / "show-coords"
        show.write_text(
            "#!/bin/sh\n"
            + (
                coords
                or "printf '1\\t4\\t4\\t1\\t4\\t4\\t100\\t5\\t4\\t80\\t100\\ta\\tb\\n'"
            )
            + "\n"
        )
        show.chmod(0o700)
        src = self.root / "组装.zip"
        with ZipFile(src, "w") as z:
            for k, data in (
                files or {"A.fa": ">a\nACGTA\n>u\nNNN\n", "B.fa": ">b\nACGT\n"}
            ).items():
                z.writestr(k, data)
        out = self.root / "assembly.zip"
        args = command_parser("set-similarity").parse_args(
            ["--input", str(src), "--assemblies", "-o", str(out)]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            side_effect=lambda name: str(self.root / name),
        ):
            args.func(args)
        return ZipFile(out)

    def test_assembly_lengths(self):
        with self.assembly_run() as z:
            self.assertIn(b"1\t1\t4\t4\t0.5\t1.0", z.read("pairs.tsv"))
            self.assertIn(b"A\tB\tu\t3\t0\t0", z.read("coverage.tsv"))
            self.assertEqual(z.read("segments.tsv"), z.read("assembly-lengths.tsv"))
            self.assertIn("pair-1-2.coords", z.namelist())

    def test_assembly_empty(self):
        with self.assembly_run(
            script="printf 'a b\\nNUCMER\\n' >pair.delta", coords="true"
        ) as z:
            self.assertIn(b"\t0\t0\t0\t0\t0.0\t0.0", z.read("pairs.tsv"))
            self.assertEqual(z.read("pair-1-2.coords"), b"")

    def test_assembly_members(self):
        for key in ["../X.fa", "A.fna", "bad.txt", "dir/B.fa"]:
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(SystemExit, "FASTA files|duplicate assembly"),
            ):
                self.assembly_run(files={"A.fa": ">a\nA\n", key: ">b\nC\n"})

    def test_assembly_bad_records(self):
        for data in ["", ">a\n>a\nA", ">x\nA\n>x\nT", ">x\nZ", "A"]:
            with (
                self.subTest(data=data),
                self.assertRaisesRegex(SystemExit, "segment|assembly characters|FASTA"),
            ):
                self.assembly_run(files={"A.fa": data, "B.fa": ">b\nC\n"})

    def test_assembly_backend_mismatch(self):
        for script in [
            "true",
            "exit 1",
            "echo bad",
            "echo '1 4 4 1 4 4 100 5 4 80 100 x b'",
            "echo '1 4 4 1 4 4 100 9 4 80 100 a b'",
        ]:
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.assembly_run(coords=script)
            self.assertFalse((self.root / "assembly.zip").exists())

    def test_assembly_contract(self):
        from oggi.plugins.rust_suite import sources

        for tool, args in [
            ("set-similarity", "--assemblies --comparisons"),
            ("set-similarity", "--threads 2"),
            ("coords-summary", "--other a.fa"),
            ("coords-summary", "--threads 2"),
        ]:
            with self.subTest(tool=tool, args=args), self.assertRaises(ValueError):
                sources(
                    command_parser(tool).parse_args(
                        ["--input", "a.fa", *args.split(), "-o", "out.zip"]
                    )
                )

    def test_multi_directional_coverage(self):
        a = "1 5 7 3 5 5 99 10 20 50 25 a b\n4 8 10 14 5 5 97 10 20 50 25 a b\n"
        b = "1 1 2 2 1 1 99 10 5 10 20 c d\n"
        with self.multi("A\tB\tone\nA\tC\ttwo\n", {"one": a, "two": b}) as z:
            self.assertEqual(len(z.namelist()), 4)
            self.assertIn(b"A\tB\tone\t2\t1\t8\t10\t0.4\t0.5", z.read("pairs.tsv"))
            self.assertIn(b"A\tB\tc\t10\t0\t0", z.read("coverage.tsv"))
            self.assertIn(b"A\tC\ttwo\t1\t0\t1\t1\t0.05\t0.2", z.read("pairs.tsv"))
            self.assertEqual(len(z.read("pairs.tsv").splitlines()), 3)

    def test_multi_escape(self):
        with self.multi(
            "A<&\t</script>\tone\n", {"one": "1 1 1 1 1 1 100 10 10 10 10 <abc> xyz\n"}
        ) as z:
            page = z.read("index.html")
            self.assertIn(b"&lt;/script&gt;", page)
            self.assertEqual(page.count(b"</script>"), 1)
            self.assertIn(b"Content-Security-Policy", page)

    def test_multi_invalid(self):
        a = "1 5 7 3 5 5 99 10 20 50 25 a b\n"
        for manifest, b in [
            ("A\tB\tone\nB\tA\ttwo\n", a),
            ("A\tA\tone\n", a),
            ("A\tB\tmissing\n", a),
            ("A\tB\tone\nA\tC\ttwo\n", a.replace("10 20", "11 20")),
            ("A\tB\ttwo\n", a.replace("99", "101")),
            ("A\tB\ttwo\n", a.replace("1 5", "0 5")),
            ("A\tB\ttwo\n", ""),
            ("A\tB\ttwo\n", "1 5 7 3 5 5 99 a b\n"),
        ]:
            with self.assertRaises(SystemExit):
                self.multi(manifest, {"one": a, "two": b})
            self.assertFalse((self.root / "result.zip").exists())

    def test_agent(self):
        self.assertEqual(set(CASES), set(EXTRA))
        plan = validate(
            [{"tool": k, "args": line.split()} for k, line in CASES.items()]
        )
        record = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(record["status"], "completed", record)
        for f, match in [
            ("support.tsv", "0.95"),
            ("similarity.tsv", "A\tB\t1\t2\t0.5"),
            ("stars.html", "星港 09"),
        ]:
            self.assertIn(match, (self.root / f).read_text())
        with ZipFile(self.root / "contrast.zip") as z:
            self.assertIn(b"X\t2\t5\t3", z.read("means.tsv"))

    def test_valley_course(self):
        import json
        import re

        (self.root / "title.txt").write_text("星港 09\n<test> & </script>")
        for pace, count in [("easy", 12), ("brisk", 18)]:
            f = self.call("valley-post", ["--pace", pace])
            doc = f.read_text()
            self.assertIn("&lt;test&gt; &amp; &lt;/script&gt;", doc)
            from html import unescape

            data = json.loads(unescape(re.search('data-track="([^"]+)"', doc)[1]))
            self.assertEqual(len(data["course"]), count)
            prior = -100
            for o in data["course"]:
                valid = [
                    t
                    for t in range(o["at"] - 48, o["at"])
                    if all(
                        0 <= i - t < 49 and data["jump"][i - t] >= o["h"]
                        for i in range(o["enter"], o["exit"] + 1)
                    )
                ]
                self.assertEqual(valid, list(range(o["first"], o["last"] + 1)))
                self.assertGreater(o["first"] - prior, 48)
                prior = o["last"]
            f.unlink()
            result = self.call("valley-post", ["--pace", pace])
            self.assertEqual(doc, result.read_text())
            result.unlink()

    def test_distances(self):
        from itertools import combinations

        from Bio import Phylo

        a = Phylo.read(self.root / "clade.nwk", "newick")
        b = Phylo.read(self.call("tree-root"), "newick")
        self.assertEqual(b.root.clades[0].name, "C")
        for x, y in combinations(["A", "B b", "C", "D"], 2):
            self.assertAlmostEqual(a.distance(x, y), b.distance(x, y))

    def test_mad_root(self):
        from Bio import Phylo

        with patch.dict(CASES, {"tree-root": "--input clade.nwk --mad -o mad.nwk"}):
            (self.root / "clade.nwk").write_text("((A:1,B:2):1,(C:3,D:4):2,E:2);")
            tree = Phylo.read(self.call("tree-root"), "newick")
            self.assertAlmostEqual(tree.distance("A"), 3.578096100114124, places=10)
            self.assertAlmostEqual(tree.distance("C", "E"), 7.0)
            self.assertAlmostEqual(tree.distance("D"), 4.421903899885876, places=10)

    def test_mad_invalid(self):
        with patch.dict(CASES, {"tree-root": "--input clade.nwk --mad -o mad.nwk"}):
            with self.assertRaises(SystemExit):
                self.call("tree-root", ["--outgroup", "C"])
            for invalid in (
                "(A:0,B:0,C:1);",
                "(A,B:2,C:1);",
                "(A:2,B:-2);",
                "(A:2,A:3);",
            ):
                (self.root / "clade.nwk").write_text(invalid)
                with self.assertRaises(SystemExit):
                    self.call("tree-root")
                self.assertFalse((self.root / "mad.nwk").exists())

    def profile_script(self, label, response, failure=False):
        script = self.root / label
        script.write_text(
            """#!/bin/sh
set -eu
test "$1" = --vanilla
echo "$2" >> "$0.calls"
if [ "$2" = -e ]; then
printf '4.5.3\\tmac\\n'
printf '%s' '"""
            + response
            + """'
exit 0
fi
"""
            + ("exit 27\n" if failure else "")
            + """test "$2" = batch.R
test "$3" = edgeR
printf 'component\\tversion\\nR\\t4.5\\nedgeR\\t4\\n' > versions.tsv
printf 'sample\\tlibrary_size\\tnorm_factor\\nS0\\t1\\t1\\nS1\\t3\\t1\\nS2\\t6\\t1\\nS3\\t8\\t1\\n' > edgeR-factors.tsv
printf 'key\\tlogFC\\tFDR\\nR0\\t-1.2\\t0.04\\nR1\\t0.1\\tNA\\n' > edgeR-2.tsv
"""
        )
        script.chmod(0o700)
        return str(script)

    def profiled(self, first, second, mode="auto", batch="edgeR"):
        with patch(
            "oggi.plugins.rust_suite.check_programs",
            return_value={"rscript": first, "seurat-script": second},
        ):
            return ZipFile(
                self.call("count-contrast", ["--batch", batch, "--r-profile", mode])
            )

    def test_profile_fallback(self):
        a = self.profile_script("a", "edgeR\t\tmissing\n")
        b = self.profile_script("b", "edgeR\t4\tloaded\n")
        with self.profiled(a, b) as z:
            self.assertEqual(
                z.read("r-profile.tsv").splitlines()[1:],
                [b"default\tedgeR\t\tmissing\tno", b"seurat\tedgeR\t4\tloaded\tyes"],
            )
            self.assertIn("results.tsv", z.namelist())
        self.assertEqual(Path(a + ".calls").read_text(), "-e\n")
        self.assertEqual(Path(b + ".calls").read_text(), "-e\nbatch.R\n")

    def test_profile_pinned(self):
        b = self.profile_script("b", "edgeR\t4\tloaded\n")
        with self.assertRaisesRegex(SystemExit, "default/edgeR: unavailable"):
            self.profiled(None, b, "default")
        self.assertFalse(Path(b + ".calls").exists())
        with self.profiled(None, b, "seurat") as z:
            self.assertNotIn(b"default", z.read("r-profile.tsv"))

    def test_profile_cannot_split(self):
        a = self.profile_script("a", "DESeq2\t1\tloaded\nedgeR\t\tmissing\n")
        b = self.profile_script("b", "DESeq2\t\tmissing\nedgeR\t4\tloaded\n")
        with self.assertRaisesRegex(
            SystemExit, "default/edgeR: missing.*seurat/DESeq2: missing"
        ):
            self.profiled(a, b, batch="both")
        self.assertFalse((self.root / "contrast.zip").exists())

    def test_profile_bad_probe(self):
        for response in [
            "",
            "other\t3\tloaded\n",
            "edgeR\t\tloaded\n",
            "edgeR\t4\tloaded\nextra\n",
        ]:
            with (
                self.subTest(response=response),
                self.assertRaisesRegex(SystemExit, "probe_failed"),
            ):
                self.profiled(self.profile_script("bad", response), None)
        self.assertFalse((self.root / "contrast.zip").exists())

    def test_profile_no_retry_after_start(self):
        a = self.profile_script("a", "edgeR\t4\tloaded\n", True)
        b = self.profile_script("b", "edgeR\t4\tloaded\n")
        with self.assertRaisesRegex(SystemExit, "27"):
            self.profiled(a, b)
        self.assertFalse(Path(b + ".calls").exists())
        self.assertFalse((self.root / "contrast.zip").exists())

    def test_profile_requires_r_task(self):
        with self.assertRaisesRegex(SystemExit, "requires"):
            self.call("count-contrast", ["--r-profile", "auto"])

    def test_batch_missing_runtime(self):
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            self.assertRaises(SystemExit),
        ):
            self.call("count-contrast", ["--batch", "both"])
        self.assertFalse((self.root / "contrast.zip").exists())

    def test_batch_invalid(self):
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value="/usr/bin/false"
        ):
            for flags in (
                ["--deseq2", "--batch", "both"],
                ["--batch", "edgeR", "--reference", "missing"],
                ["--batch", "DESeq2"],
            ):
                with self.subTest(flags=flags), self.assertRaises(SystemExit):
                    self.call("count-contrast", flags)
                self.assertFalse((self.root / "contrast.zip").exists())

    def test_batch_model_contract(self):
        import csv
        import io

        fake = self.root / "fakeR"
        fake.write_text("""#!/bin/sh
set -eu
test "$1" = --vanilla
test "$2" = batch.R
test "$3" = edgeR
printf 'component\\tversion\\nR\\t4.5\\nedgeR\\t4\\n' > versions.tsv
printf 'sample\\tlibrary_size\\tnorm_factor\\nS0\\t1\\t1\\nS1\\t3\\t1\\nS2\\t6\\t1\\nS3\\t8\\t1\\n' > edgeR-factors.tsv
printf 'key\\tlogFC\\tFDR\\nR0\\t-1.2\\t0.04\\nR1\\t0.1\\tNA\\n' > edgeR-2.tsv
""")
        fake.chmod(0o700)
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(fake)):
            with ZipFile(self.call("count-contrast", ["--batch", "edgeR"])) as z:
                rows = list(
                    csv.DictReader(
                        io.StringIO(z.read("results.tsv").decode()), delimiter="\t"
                    )
                )
                self.assertEqual(
                    [(r["id"], r["log2FoldChange"], r["padj"]) for r in rows],
                    [("X", "-1.2", "0.04"), ("Y", "0.1", "NA")],
                )
                self.assertIn(b"second vs first", z.read("index.html"))
                self.assertNotIn("DESeq2-2.tsv", z.namelist())
            (self.root / "contrast.zip").unlink()
            fake.write_text(fake.read_text().replace("R1", "R3"))
            with self.assertRaises(SystemExit):
                self.call("count-contrast", ["--batch", "edgeR"])
            self.assertFalse((self.root / "contrast.zip").exists())

    def offline_r(self, rows, second="", requested="A", flags=()):
        path = self.root / "environment.zip"
        header = "Package\tVersion\tDepends\tImports\tLinkingTo\n"
        with ZipFile(path, "w") as z:
            z.writestr("default.tsv", header + "R\t4.4.0\t\t\t\n" + rows)
            z.writestr("seurat.tsv", header + second)
        (self.root / "packages.txt").write_text(requested)
        with (
            patch(
                "oggi.plugins.rust_suite.resolve_program",
                side_effect=AssertionError("offline resolved R"),
            ),
            patch(
                "oggi.plugins.rust_suite.seurat_runtime",
                side_effect=AssertionError("offline resolved Seurat"),
            ),
        ):
            return ZipFile(
                self.call(
                    "r-packages",
                    ["--from-snapshot", str(path), "-o", "audit.zip", *flags],
                )
            )

    def test_runtime_chain(self):
        with self.offline_r(
            "A\t1.2\tB\t\t\nB\t2.2\t\tC (>= 1.10)\tD\nC\t1.9\t\t\t\n"
        ) as z:
            self.assertIn(b"default\tA\t1.2\tblocked\t3\t2", z.read("checks.tsv"))
            self.assertIn(
                b"conflict\tA -> B -> C\tImports\t>=\t1.10\t1.9", z.read("issues.tsv")
            )
            self.assertIn(b"missing\tA -> B -> D\tLinkingTo", z.read("issues.tsv"))
            self.assertIn(b"seurat\tA\t\tunavailable", z.read("checks.tsv"))

    def test_runtime_cycle(self):
        with self.offline_r("A\t1.2\tB, C\t\t\nB\t2.2\tA, C\t\t\nC\t1.9\tD\t\t\n") as z:
            self.assertIn(b"A -> C -> D", z.read("issues.tsv"))
            self.assertEqual(z.read("issues.tsv").count(b"missing"), 1)

    def test_runtime_constraints(self):
        with self.offline_r(
            "A\t1.0\tR (>= 4.4), B (== 2.1.0)\tB (> 2), B (<= 2.1), B (< 2.2), B (!= 3)\t\nB\t2-1\t\t\t\n"
        ) as z:
            self.assertIn(b"default\tA\t1.0\tok\t3\t0", z.read("checks.tsv"))
            self.assertEqual(z.read("dependencies.tsv").count(b"\tok\n"), 6)

    def test_runtime_profiles_separate(self):
        with self.offline_r(
            "A\t1.2\tR (>= 4.5)\t\t\n", "R\t4.6\t\t\t\nA\t2.0\tR (>= 4.5)\t\t\n"
        ) as z:
            self.assertIn(b"default\tA\t1.2\tblocked", z.read("checks.tsv"))
            self.assertIn(b"seurat\tA\t2.0\tok", z.read("checks.tsv"))

    def test_runtime_bad_snapshot(self):
        for raw in [
            "A\t1.0\t\t\t\n" * 2,
            "A\t1..1\t\t\t\n",
            "A\t1\tB (x 1)\t\t\n",
            "A\t1\t<script>\t\t\n",
            "X\t1\t\n",
        ]:
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                self.offline_r(raw)
            self.assertFalse((self.root / "audit.zip").exists())

    def test_runtime_modes(self):
        for mode in ["--snapshot", "--runtime-report"]:
            with self.assertRaises(SystemExit):
                self.offline_r("", flags=[mode])

    def test_runtime_snapshot_unavailable(self):
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            patch("oggi.plugins.rust_suite.seurat_runtime", return_value=None),
            self.assertRaises(SystemExit),
        ):
            self.call("r-packages", ["--snapshot", "-o", "snap.zip"])
        self.assertFalse((self.root / "snap.zip").exists())

    def diagnostic(self, default=None, seurat=None):
        with patch(
            "oggi.plugins.rust_suite.check_programs",
            return_value={"rscript": default, "seurat-script": seurat},
        ):
            return ZipFile(self.call("r-packages", ["--runtime-report", "-o", "r.zip"]))

    def test_runtime_unavailable(self):
        with self.diagnostic() as z:
            self.assertEqual(z.read("sessions.tsv").count(b"unavailable"), 2)
            self.assertEqual(z.read("tools.tsv").count(b"unavailable"), 7)
            self.assertEqual(z.read("packages.tsv").count(b"default\tDESeq2\t"), 1)

    def test_runtime_profiles(self):
        fake = self.root / "Rscript"
        fake.write_text(
            '#!/bin/sh\n[ "$1" = --vanilla ] && [ "$2" = -e ] || exit 1\nshift 4\nprintf \'4.5.3\\tmac\\n\'\nfor pkg in "$@"; do printf \'%s\\t\\tmissing\\n\' "$pkg"; done\n'
        )
        fake.chmod(0o700)
        with self.diagnostic(str(fake), "/missing/runtime") as z:
            self.assertIn(b"default\t4.5.3\tmac\tstarted", z.read("sessions.tsv"))
            self.assertIn(b"seurat\t\t\tstart_failed", z.read("sessions.tsv"))
            self.assertIn(b"default\tedgeR\tmissing", z.read("tools.tsv"))

    def test_runtime_truncated(self):
        with self.assertRaises(SystemExit):
            self.diagnostic("/usr/bin/true")
        self.assertFalse((self.root / "r.zip").exists())

    def test_runtime_validation(self):
        for flags in [["--runtime-report"], ["-o", "r.zip"]]:
            with self.assertRaises(SystemExit):
                self.call("r-packages", flags)
        (self.root / "packages.txt").write_text("stats;quit()\n")
        with self.assertRaises(SystemExit):
            self.diagnostic()
        self.assertFalse((self.root / "r.zip").exists())

    def test_missing_runtime(self):
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            self.assertIn("Rscript unavailable", self.call("r-packages").read_text())
            with self.assertRaises(SystemExit):
                self.call("count-contrast", ["--deseq2"])
            self.assertFalse((self.root / "contrast.zip").exists())

    def test_invalid(self):
        for k, file, bad in [
            ("tree-root", "clade.nwk", "(D:3,E:2);"),
            ("tree-support", "supports.nwk", "(A,B);"),
            (
                "count-contrast",
                "groups.tsv",
                FILES["groups.tsv"].replace("A\tfirst", "D\tfirst"),
            ),
        ]:
            with self.subTest(k=k):
                fixtures(self.root)
                (self.root / file).write_text(bad)
                with self.assertRaises(SystemExit):
                    self.call(k)

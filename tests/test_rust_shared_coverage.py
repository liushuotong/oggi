import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def block(a, b, ref=True):
    n = abs(a - b) + 1
    start, end, other, stop = (a, b, 1, n) if ref else (1, n, a, b)
    return f"{start}\t{end}\t{other}\t{stop}\t{n}\t{n}\t99\t12\t12\t0\t0\tx\tx\n"


@unittest.skipUnless(executable(), "requires Rust")
class Shared(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "result.zip"

    def run_shared(self, items, reference="R", lengths=""):
        source = self.root / "多组.zip"
        with ZipFile(source, "w") as z:
            manifest = "left\tright\tfile\n"
            for i, (l, r, data) in enumerate(items):
                z.writestr(f"{i}.coords", data)
                manifest += f"{l}\t{r}\t{i}.coords\n"
            z.writestr("manifest.tsv", manifest)
            if lengths:
                z.writestr("assembly-lengths.tsv", "group\tsegment\tlength\n" + lengths)
        args = command_parser("set-similarity").parse_args(
            [
                "--input",
                str(source),
                "--comparisons",
                "--shared-reference",
                reference,
                "-o",
                str(self.out),
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def test_partition(self):
        d = self.run_shared(
            [
                ("R", "A", block(1, 5) + block(3, 6) + block(7, 8)),
                ("B", "R", block(10, 5, False)),
                ("A", "C", block(2, 3)),
            ]
        )
        self.assertEqual(
            d["shared-intervals.tsv"].splitlines()[1:],
            [
                "x\t0\t4\t4\t1\t1",
                "x\t4\t8\t4\t2\t3",
                "x\t8\t10\t2\t1\t2",
                "x\t10\t12\t2\t0\t0",
            ],
        )
        self.assertEqual(
            d["shared-depth.tsv"].splitlines()[1:],
            ["0\t2\t12\t12", "1\t6\t10\t12", "2\t4\t4\t12"],
        )
        self.assertIn("C\t\t\tmissing", d["shared-groups.tsv"])
        self.assertIn('href="shared.html"', d["index.html"])

    def test_pair_union(self):
        d = self.run_shared([
            ("R", "A", block(1, 5) + block(3, 6) + block(7, 8)),
            ("B", "R", block(10, 5, False)),
            ("A", "C", block(2, 3)),
        ])
        self.assertEqual(d["shared-pairs.tsv"].splitlines()[1:],
                         ["A\tB\t4\t2\t4\t10\t0.400000000\t\t\t"])
        self.assertIn('href="shared-pairs.tsv"', d["shared.html"])

    def test_pair_no_coverage(self):
        d = self.run_shared([("R", "A", ""), ("B", "R", "")],
                            lengths="A\tx\t12\nR\tx\t12\nB\tx\t12\n")
        self.assertEqual(d["shared-pairs.tsv"].splitlines()[1],
                         "A\tB\t0\t0\t0\t0\t\t\t\t")

    def test_pair_disjoint(self):
        d = self.run_shared([("R", "A", block(1, 3)), ("R", "B", block(4, 6))])
        self.assertIn("A\tB\t3\t3\t0\t6\t0.000000000", d["shared-pairs.tsv"])

    def test_missing_vs_empty(self):
        d = self.run_shared(
            [("A", "R", "")], lengths="A\tx\t12\nR\tx\t12\nR\ty\t1\nB\tx\t12\n"
        )
        self.assertIn("A\t0\t0\tcompared", d["shared-groups.tsv"])
        self.assertIn("B\t\t\tmissing", d["shared-groups.tsv"])
        self.assertIn("0\t13\t13\t13", d["shared-depth.tsv"])

    def test_escape(self):
        d = self.run_shared([("R", "</script>", block(1, 1))])
        self.assertEqual(d["shared.html"].count("</script>"), 1)
        self.assertIn("\\u003c/script>", d["shared.html"])

    def test_39_groups(self):
        d = self.run_shared(
            [("R", f"G{i:02}", block(1, 12 if i == 38 else 4)) for i in range(39)]
        )
        self.assertEqual(len(d["shared-pairs.tsv"].splitlines()), 742)
        self.assertIn("G00\tG38\t0\t8\t4\t12\t0.333333333", d["shared-pairs.tsv"])
        self.assertTrue(
            d["shared-intervals.tsv"].endswith(f"x\t4\t12\t8\t1\t{1 << 38}\n")
        )

    def test_reference_errors(self):
        for ref in ["r", "C"]:
            with self.subTest(ref=ref), self.assertRaises(SystemExit):
                self.run_shared(
                    [("R", "A", block(1, 3))], ref, "R\tx\t12\nA\tx\t12\nC\tx\t12\n"
                )
            self.assertFalse(self.out.exists())

    def test_member_table_rejected(self):
        src = self.root / "groups.tsv"
        src.write_text("set\titem\nA\t1\nB\t2\n")
        args = command_parser("set-similarity").parse_args(
            [
                "--input",
                str(src),
                "--shared-reference",
                "A",
                "-o",
                str(src.with_name("other.tsv")),
            ]
        )
        with self.assertRaises(SystemExit):
            args.func(args)


class Projects(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.source("a", [("R", "A", block(2, 6))])

    def source(self, name, rows, lengths=""):
        p = self.root / (name + ".zip")
        with ZipFile(p, "w") as z:
            manifest = "left\tright\tfile\n"
            for i, (l, r, d) in enumerate(rows):
                z.writestr(f"{i}.coords", d)
                manifest += f"{l}\t{r}\t{i}.coords\n"
            z.writestr("manifest.tsv", manifest)
            if lengths:
                z.writestr("assembly-lengths.tsv", "group\tsegment\tlength\n" + lengths)
        return p

    def project(self, src, *options, name="result", compare=True):
        dest = self.root / (name + ".zip")
        args = command_parser("set-similarity").parse_args(
            [
                "--input",
                str(src),
                *(["--comparisons"] if compare else []),
                *map(str, options),
                "-o",
                str(dest),
            ]
        )
        args.func(args)
        with ZipFile(dest) as z:
            return {f: z.read(f) for f in z.namelist()}

    def test_reopen(self):
        first = self.project(self.a, "--save-project")
        second = self.project(self.root / "result.zip", name="replay")
        for key in (
            "manifest.tsv",
            "pairs.tsv",
            "pair-0001.coords",
            "project-pairs.tsv",
        ):
            self.assertEqual(first[key], second[key])

    def test_overlap(self):
        b = self.source("b", [("R", "B", block(4, 8)), ("R", "A", block(2, 6))])
        d = self.project(self.a, "--project-add", b)
        self.assertEqual(d["project-import.tsv"].count(b"duplicate"), 1)
        self.assertEqual(d["pair-0002.coords"], block(4, 8).encode())
        self.assertIn(b"A\tB\tmissing", d["project-pairs.tsv"])

    def test_conflicts(self):
        for row in [("A", "R", block(2, 6)), ("R", "A", block(3, 6))]:
            with self.assertRaises(SystemExit):
                self.project(self.a, "--project-add", self.source("b", [row]))

    def test_lengths(self):
        a = self.source(
            "full",
            [("R", "A", block(2, 6)), ("R", "B", "")],
            "R\tx\t12\nA\tx\t12\nB\tx\t12\n",
        )
        d = self.project(a, "--save-project")
        self.assertIn(b"B\tR\tempty\t0", d["project-pairs.tsv"])
        self.assertIn(b"A\tB\tmissing\t\t\t", d["project-pairs.tsv"])
        for b in [
            self.a,
            self.source("other", [("R", "C", block(2, 6))], "R\tx\t15\nC\tx\t12\n"),
        ]:
            with self.assertRaises(SystemExit):
                self.project(a, "--project-add", b)

    def test_selection(self):
        b = self.source("b", [("B", "C", block(4, 8))])
        g = self.root / "groups.txt"
        for groups in ["A\nZ", "A\nB", "R"]:
            g.write_text(groups)
            with self.assertRaises(SystemExit):
                self.project(self.a, "--project-add", b, "--project-groups", g)
        g.write_text("B\nC")
        with self.assertRaises(SystemExit):
            self.project(
                self.a,
                "--project-add",
                b,
                "--project-groups",
                g,
                "--shared-reference",
                "R",
            )
        d = self.project(self.a, "--project-add", b, "--project-groups", g)
        self.assertIn(b"excluded", d["project-import.tsv"])
        self.assertEqual(d["pair-0001.coords"], block(4, 8).encode())

    def test_duplicate_entry(self):
        b = self.source("b", [("B", "C", block(4, 8))])
        with self.assertWarns(UserWarning), ZipFile(b, "a") as z:
            z.writestr("0.coords", "")
        with self.assertRaises(SystemExit):
            self.project(self.a, "--project-add", b)

    def test_mode(self):
        with self.assertRaises(SystemExit):
            self.project(self.a, "--save-project", compare=False)

"""Average-linkage clustering of generic member sets."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class SetCluster(unittest.TestCase):
    def call(self, data, *flags, suffix=".zip", cluster=True):
        with TemporaryDirectory() as temp:
            src = Path(temp) / "sets.tsv"
            out = Path(temp) / ("report" + suffix)
            src.write_text("set\titem\n" + data)
            opts = ["--cluster-sets"] if cluster else []
            args = command_parser("set-similarity").parse_args(
                ["--input", str(src), *opts, *flags, "-o", str(out)]
            )
            args.func(args)
            if suffix == ".tsv":
                return out.read_text()
            with ZipFile(out) as z:
                return {k: z.read(k).decode() for k in z.namelist()}

    def test_average_linkage(self):
        data = "".join(
            f"{k}\t{v}\n"
            for k, vs in zip("ABCD", ["1234", "123", "12", "4"])
            for v in vs
        )
        rows = self.call(data)["merges.tsv"].splitlines()
        self.assertEqual(rows[1], "5\t1\t2\t0.250000000000\t2")
        self.assertAlmostEqual(float(rows[2].split()[3]), 5 / 12)
        self.assertAlmostEqual(float(rows[3].split()[3]), 11 / 12)

    def test_duplicate(self):
        z = self.call("A\tx\nB\tx\nA\tx\n")
        self.assertEqual(z["tree.nwk"], "('A':0.000000000000,'B':0.000000000000);\n")
        self.assertIn("A\tB\t1\t1\t1\n", z["pairs.tsv"])

    def test_compatibility(self):
        data = "X\t1\nY\t2\nY\t1\n"
        self.assertEqual(
            self.call(data)["pairs.tsv"], self.call(data, suffix=".tsv", cluster=False)
        )

    def test_ties(self):
        z = self.call("C\t3\nA\t1\nB\t2\n")
        self.assertEqual(z, self.call("B\t2\nC\t3\nA\t1\n"))
        self.assertIn("4\t1\t2\t1.000000000000", z["merges.tsv"])

    def test_matrix_order(self):
        z = self.call("C\t1\nA\t1\nB\t2\n")
        self.assertEqual(z["matrix.tsv"].splitlines()[0], "set\tA\tC\tB")
        self.assertEqual(
            z["matrix.tsv"].splitlines()[1],
            "A\t1.000000000000\t1.000000000000\t0.000000000000",
        )

    def test_escape(self):
        z = self.call("O'Brien\t</script>\n中文\t<svg>\n")
        self.assertIn("'O''Brien'", z["tree.nwk"])
        self.assertEqual(z["index.html"].count("</script>"), 1)
        self.assertNotIn("<svg>", z["index.html"])

    def test_limit(self):
        with self.assertRaises(SystemExit):
            self.call("".join(f"{i}\tx\n" for i in range(129)))

    def test_conflicts(self):
        for flag in ["--assemblies", "--comparisons", "--save-project"]:
            with self.assertRaises(SystemExit):
                self.call("A\t1\nB\t2\n", flag)

    def test_suffix(self):
        with self.assertRaises(SystemExit):
            self.call("A\t1\nB\t2\n", suffix=".tsv")

    def test_empty_item(self):
        with self.assertRaises(SystemExit):
            self.call("A\t1\nB\t\n")

    def test_exact_regions(self):
        z = self.call("A\tx\nB\tx\nC\tx\nA\ty\nB\ty\nA\tz\nA\tz\n")
        self.assertEqual(z["patterns.tsv"].splitlines()[1:], [
            "1\t1\t1\t1", "2\t2\t1,2\t1", "3\t3\t1,2,3\t1"
        ])
        self.assertEqual(z["members.tsv"].splitlines()[1:], ["1\tz", "2\ty", "3\tx"])
        self.assertEqual(z["spectrum.tsv"].splitlines()[1:], [
            "1\t1\t3", "2\t1\t2", "3\t1\t1"
        ])

    def test_full_width_mask(self):
        z = self.call("".join(f"G{i:03}\tx\n" for i in range(128)) + "G127\ty\n")
        self.assertIn("1\t1\t128\t1", z["patterns.tsv"])
        self.assertEqual(z["spectrum.tsv"].splitlines()[-1], "128\t1\t1")

    def test_empty_degrees(self):
        z = self.call("A\ta\nB\tb\nC\tc\n")
        self.assertEqual(z["spectrum.tsv"].splitlines()[1:], [
            "1\t3\t3", "2\t0\t0", "3\t0\t0"
        ])

    def test_pattern_ranking(self):
        z = self.call("A\ta\nB\tb\nB\tc\nB\td\nA\td\n")
        self.assertEqual(z["patterns.tsv"].splitlines()[1], "1\t1\t2\t2")
        self.assertEqual(z["members.tsv"].splitlines()[1:3], ["1\tb", "1\tc"])

    def test_leaf_numbers_not_ranks(self):
        z = self.call("A,B\tone\nB\ttwo\n中\tone\n")
        self.assertIn("\t1,3\t1", z["patterns.tsv"])
        self.assertIn("3\t中\t1\t2", z["groups.tsv"])

    def test_curve_matches_enumeration(self):
        from itertools import combinations
        from statistics import mean

        groups = [set(row) for row in ["abc", "bcde", "acf", "bc", "bg", "cdef", "ab"]]
        data = "".join(f"{i}\t{x}\n" for i, group in enumerate(groups) for x in group)
        files = self.call(data + data)
        rows = files["accumulation.tsv"].splitlines()[1:]
        self.assertEqual(len(rows), len(groups))
        for k, row in enumerate(rows, 1):
            size, union, intersection = row.split("\t")
            self.assertEqual(int(size), k)
            for op, actual in [(set.union, union), (set.intersection, intersection)]:
                expected = mean(len(op(*g)) for g in combinations(groups, k))
                self.assertAlmostEqual(float(actual), expected, places=11)

    def test_curve_full_width(self):
        data = "".join(f"{i}\tall\n{i}\t{i}\n" for i in range(128))
        rows = self.call(data)["accumulation.tsv"].splitlines()[1:]
        self.assertEqual(len(rows), 128)
        for k, row in enumerate(rows, 1):
            self.assertEqual(list(map(float, row.split())), [k, k + 1, 2 if k == 1 else 1])

    def test_curve_identical_groups(self):
        z = self.call("A\ta\nB\ta\n")
        self.assertIn('id="growthPlot"', z["index.html"])
        self.assertEqual(z["accumulation.tsv"].count("\t1.000000000000\t1.000000000000\n"), 2)

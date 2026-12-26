"""Order audit of existing multi-group coordinate tables."""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def row(a, b, c, d, y="y", x="x"):
    return f"{a}\t{b}\t{c}\t{d}\t{abs(a - b) + 1}\t{abs(c - d) + 1}\t99\t100\t100\t0\t0\t{x}\t{y}\n"


@unittest.skipUnless(executable(), "requires Rust")
class Order(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def call(self, data, ref="R", more="", lengths="", flags=()):
        src = self.dir / "in.zip"
        dst = self.dir / "out.zip"
        with ZipFile(src, "w") as z:
            z.writestr(
                "manifest.tsv",
                "left\tright\tfile\nR\tA\ta.coords\n"
                + ("B\tR\tb.coords\n" if more else ""),
            )
            z.writestr("a.coords", data)
            if more:
                z.writestr("b.coords", more)
            if lengths:
                z.writestr("assembly-lengths.tsv", "group\tsegment\tlength\n" + lengths)
        args = command_parser("set-similarity").parse_args(
            [
                "--input",
                str(src),
                "--comparisons",
                "--shared-reference",
                ref,
                "--ordered-blocks",
                *flags,
                "-o",
                str(dst),
            ]
        )
        args.func(args)
        with ZipFile(dst) as z:
            return {
                k: list(csv.DictReader(z.read(k).decode().splitlines(), delimiter="\t"))
                for k in z.namelist()
                if k.endswith(".tsv")
            }

    def test_global(self):
        z = self.call(row(1, 15, 1, 15) + row(1, 10, 1, 10) + row(11, 20, 11, 20))
        self.assertEqual(z["chains.tsv"][0]["reference_bp"], "20")
        self.assertEqual(
            [r["line"] for r in z["block-order.tsv"] if r["status"] == "selected"],
            ["2", "3"],
        )

    def test_reverse(self):
        z = self.call(row(11, 20, 20, 11) + row(10, 1, 21, 30))
        self.assertEqual(z["chains.tsv"][0]["strand"], "-")
        self.assertEqual(z["chains.tsv"][0]["reference_bp"], "20")

    def test_right_reference(self):
        z = self.call(row(1, 12, 5, 7) + row(20, 33, 8, 12), ref="A")
        self.assertEqual(z["chains.tsv"][0]["reference_bp"], "8")
        self.assertEqual(z["block-order.tsv"][0]["reference_segment"], "y")

    def test_cross(self):
        z = self.call(row(1, 10, 21, 30) + row(11, 20, 1, 10))
        self.assertEqual(z["ordered-groups.tsv"][0]["covered_bp"], "10")
        self.assertEqual(z["shared-groups.tsv"][0]["covered_bp"], "20")

    def test_overlap(self):
        z = self.call(row(1, 5, 1, 5) + row(6, 15, 5, 14))
        self.assertEqual(z["chains.tsv"][0]["reference_bp"], "10")

    def test_direction_tie(self):
        z = self.call(row(1, 10, 10, 1) + row(11, 20, 11, 20))
        self.assertEqual(
            [(r["strand"], r["selected"], r["tied_best"]) for r in z["chains.tsv"]],
            [("+", "true", "true"), ("-", "false", "true")],
        )

    def test_alternative(self):
        z = self.call(row(1, 6, 1, 6) + row(7, 10, 7, 10) + row(1, 10, 10, 1, "z"))
        self.assertEqual(z["chains.tsv"][0]["other_segment"], "z")
        self.assertEqual(
            sum(r["status"] == "alternative" for r in z["block-order.tsv"]), 2
        )

    def test_ambiguous(self):
        z = self.call(row(1, 1, 2, 3))
        self.assertFalse(z["chains.tsv"])
        self.assertEqual(z["block-order.tsv"][0]["status"], "unoriented")
        self.assertEqual(z["ordered-depth.tsv"][0]["exact_bp"], "100")

    def test_shared(self):
        z = self.call(row(1, 15, 1, 15), more=row(1, 20, 30, 11, x="q", y="x"))
        self.assertEqual(z["ordered-depth.tsv"][2]["exact_bp"], "5")

    def test_pair_reverse(self):
        z = self.call(row(1, 15, 1, 15), more=row(1, 20, 30, 11, x="q", y="x"))
        p, = z["ordered-pairs.tsv"]
        self.assertEqual([p[k] for k in ("both_bp", "same_bp", "opposite_bp", "tied_bp")],
                         ["5", "0", "5", "0"])

    def test_pair_tied(self):
        z = self.call(row(1, 10, 10, 1) + row(11, 20, 11, 20),
                      more=row(1, 20, 1, 20, x="q", y="x"))
        p, = z["ordered-pairs.tsv"]
        self.assertEqual([p[k] for k in ("both_bp", "same_bp", "opposite_bp", "tied_bp")],
                         ["10", "0", "0", "10"])
        self.assertEqual(z["shared-pairs.tsv"][0]["both_bp"], "20")

    def test_pair_same(self):
        z = self.call(row(1, 12, 12, 1), more=row(1, 20, 20, 1, x="q", y="x"))
        self.assertEqual(z["ordered-pairs.tsv"][0]["same_bp"], "12")

    def test_empty(self):
        z = self.call("", lengths="R\tx\t100\nA\ty\t100\nC\tz\t100\n")
        self.assertEqual(
            [r["status"] for r in z["ordered-groups.tsv"]], ["compared", "missing"]
        )
        self.assertFalse(z["block-order.tsv"])

    def test_reference_required(self):
        with self.assertRaises(SystemExit):
            self.call(row(1, 2, 1, 2), ref="")
        self.assertFalse((self.dir / "out.zip").exists())

    def macro(self, *args, **kwargs):
        import json
        self.call(*args, **kwargs)
        with ZipFile(self.dir / "out.zip") as z:
            for name in ("index.html", "ordered.html"):
                self.assertIn(b'href="macro.html"', z.read(name))
            html = z.read("macro.html").decode()
            return json.loads(html.split('type="application/json">', 1)[1].split("</script>", 1)[0])

    def test_macro_reverse_rank(self):
        ref, segments, groups, missing, full = self.macro(row(11, 20, 20, 11) + row(10, 1, 21, 30))
        self.assertEqual((ref, groups, missing, full), ("R", ["A"], [], False))
        lane, = segments[0][2]
        self.assertEqual(lane[:7], ["A", "a.coords", "y", "100", True, True, False])
        self.assertEqual(lane[-1], [[2, "0", "10", "20", "30"], [1, "10", "20", "10", "20"]])

    def test_macro_swapped(self):
        ref, segments, *_ = self.macro(row(10, 21, 5, 2), ref="A")
        self.assertEqual(ref, "A")
        self.assertEqual(segments, [["y", "100", [["R", "a.coords", "x", "100",
                         True, True, False, [[1, "1", "5", "9", "21"]]]]]])

    def test_macro_ties(self):
        data = self.macro(row(1, 10, 10, 1) + row(11, 20, 11, 20))
        self.assertEqual([lane[4:7] for lane in data[1][0][2]],
                         [[False, True, True], [True, False, True]])

    def test_macro_empty(self):
        data = self.macro("", lengths="R\tx\t100\nA\ty\t100\nC\tz\t100\n")
        self.assertEqual(data, ["R", [["x", "100", []]], ["A"], ["C"], True])

    def test_macro_names_and_segments(self):
        token = "</script><b>"
        data = self.macro(row(1, 2, 1, 2, y=token) + row(1, 1, 1, 1, x="z"))
        self.assertEqual(data[1][0][2][0][2], token)
        self.assertEqual(data[1][1], ["z", "100", []])

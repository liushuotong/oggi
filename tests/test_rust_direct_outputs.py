"""Verify native file outputs independently of Agent subprocess tests."""
import ast
import csv
from pathlib import Path
import re
import tempfile
import unittest

from oggi import command_parser


class DirectOutputs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def export(self, tool, text, output, *options):
        source = self.root / "input.txt"
        source.write_text(text, encoding="utf-8")
        dest = self.root / output
        args = command_parser(tool).parse_args(
            ["--input", str(source), *options, "-o", str(dest)]
        )
        args.func(args)
        return dest.read_text(encoding="utf-8")

    def test_span_totals_and_direction_per_pair(self):
        result = self.export(
            "coords-summary",
            "1\t10\t10\t1\t10\t10\t90\tX\tY\n"
            "5\t7\t2\t4\t3\t3\t100\tX\tZ\n"
            "4\t1\t8\t5\t4\t4\t95\tX\tY\n",
            "summary.tsv",
        )
        rows = list(csv.reader(result.splitlines(), delimiter="\t"))
        self.assertEqual(rows[1:], [
            ["X", "Y", "2", "1", "14", "14"],
            ["X", "Z", "1", "0", "3", "3"],
        ])

    def test_tile_title_escaping_and_seeded_permutation(self):
        def board(seed, label):
            html = self.export(
                "tile-survey", "\n星图 <test> & </script>\n第二行标题",
                f"board-{label}.html", "--seed", str(seed),
            )
            self.assertIn("星图 &lt;test&gt; &amp; &lt;/script&gt;", html)
            self.assertNotIn("第二行标题", html)
            match = re.search(r'data-order="(\[[0-9, ]+\])"', html)
            self.assertIsNotNone(match)
            order = ast.literal_eval(match[1])
            self.assertEqual(sorted(order), list(range(81)))
            return order

        first = board(12, "first")
        self.assertEqual(first, board(12, "repeat"))
        self.assertNotEqual(first, board(13, "other"))

"""Verify numeric encodings in the actual chart SVGs and ZIP index."""

import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from oggi import command_parser

HEADER = "group\tlabel\tvalue\tcount\tp\n"
DATA = HEADER + "A/B\t第一项\t2\t1\t1\nA:B\t第二项\t8\t4\t0\n"


class PlotScales(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def render(self, tool, data, *args):
        path = self.root / "source.tsv"
        path.write_text(data, encoding="utf-8")
        out = self.root / ("out.zip" if tool == "batch-bubble" else "out.svg")
        options = command_parser(tool).parse_args(
            ["--input", str(path), *args, "-o", str(out)]
        )
        options.func(options)
        return out

    def batches(self, data, *flags):
        with ZipFile(self.render("batch-bubble", data, *flags)) as z:
            index = list(
                csv.DictReader(
                    z.read("index.tsv").decode().splitlines(), delimiter="\t"
                )
            )
            self.assertEqual(len(index) + 1, len(z.namelist()))
            return {r["group"]: ET.fromstring(z.read(r["file"])) for r in index}

    def positions(self, groups):
        return [
            (float(c.get("cx")), float(c.get("r")))
            for g in groups.values()
            for c in g.findall(".//{*}g/{*}g/{*}circle")
        ]

    def test_independent_by_default(self):
        groups = self.batches(DATA)
        self.assertEqual(list(groups), ["A/B", "A:B"])
        self.assertEqual(self.positions(groups), [(890, 17), (890, 17)])

    def test_same_scale_in_two_files(self):
        groups = self.batches(DATA, "--shared-scale")
        self.assertEqual(self.positions(groups), [(470, 8.5), (890, 17)])
        for g in groups.values():
            self.assertIn("Shared scale", "".join(g.itertext()))
            self.assertIn("4", "".join(g.itertext()))

    def test_zero_and_mixed_values(self):
        groups = self.batches(
            HEADER + "a\tx\t-4\t9\t0\nb\ty\t0\t1\t1\nb\tz\t4\t9\t0\n", "--shared-scale"
        )
        self.assertEqual([p[0] for p in self.positions(groups)], [330, 610, 890])

    def test_limits_across_groups(self):
        data = HEADER + "a\tx\t-1e308\t1\t1\nb\ty\t1e308\t1\t1\n"
        with self.assertRaisesRegex(SystemExit, "exceed chart scale"):
            self.batches(data, "--shared-scale")
        self.assertFalse((self.root / "out.zip").exists())

    def test_signed_bars_share_baseline(self):
        tree = ET.parse(self.render("barplot", "label\tvalue\n左\t-2\n中\t0\n右\t6\n"))
        rects = tree.findall(".//{*}g/{*}g/{*}rect")
        self.assertEqual(
            [(float(r.get("x")), float(r.get("width"))) for r in rects],
            [(330, 140), (470, 0), (470, 420)],
        )

    def test_bubble_labels_and_endpoint_colors(self):
        tree = ET.parse(self.render("go-bubble", DATA, "--title", "A<&B"))
        self.assertEqual(tree.find("{*}title").text, "A<&B")
        circles = tree.findall(".//{*}g/{*}g/{*}circle")
        self.assertEqual(
            [r.get("fill") for r in circles], ["rgb(30,125,145)", "rgb(199,49,80)"]
        )
        self.assertEqual([float(r.get("r")) ** 2 for r in circles], [72.25, 289])

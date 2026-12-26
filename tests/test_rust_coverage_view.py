"""Saved selections in existing coverage matrices must not alter statistics."""

import json
import unittest

import test_rust_three_reports as three


class View(unittest.TestCase):
    setUp = three.Reports.setUp
    invoke = three.Reports.invoke

    def apply(self, **changes):
        view = {
            "version": 1,
            "groups": ["C", "A", "B"],
            "visible": ["B", "A"],
            "highlighted": ["B"],
        }
        view.update(changes)
        file = self.root / "view.json"
        file.write_text(json.dumps(view))
        return self.invoke(
            65, f"--comparisons --coverage-matrix --coverage-view {file}"
        )

    def test_roundtrip(self):
        original = self.invoke(65)
        data = self.apply()
        self.assertEqual(json.loads(data["coverage-view.json"])["visible"], ["B", "A"])
        self.assertNotIn("coverage-view.json", original)
        self.assertNotEqual(
            original["coverage-matrix.html"], data["coverage-matrix.html"]
        )
        for k in original:
            if k != "coverage-matrix.html":
                self.assertEqual(data[k], original[k])

    def test_invalid(self):
        for opts in [
            {"version": 2},
            {"visible": []},
            {"groups": ["A", "B"]},
            {"groups": ["A", "A", "B"]},
            {"visible": ["D"]},
            {"highlighted": ["A", "A"]},
            {"other": True},
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.apply(**opts)
            self.assertFalse((self.root / f"{self.i}.zip").exists())

    def test_requires_matrix(self):
        with self.assertRaisesRegex(SystemExit, "requires --coverage-matrix"):
            self.invoke(65, "--comparisons --coverage-view anything.json")

    def test_large_view(self):
        file = self.root / "view.json"
        file.write_bytes(b" " * 1048577)
        with self.assertRaisesRegex(SystemExit, "exceeds 1 MiB"):
            self.invoke(65, f"--comparisons --coverage-matrix --coverage-view {file}")

    def test_selected_order_and_direction(self):
        data = self.apply()
        self.assertEqual(
            data["coverage-selected.tsv"],
            b"group\tB\tA\nB\t-\t0.5\nA\t0.4\t-\n",
        )
        self.assertNotIn("coverage-selected.tsv", self.invoke(65))

    def test_unobserved_pair(self):
        data = self.apply(visible=["C", "B"], highlighted=["A"])
        self.assertEqual(
            data["coverage-selected.tsv"],
            b"group\tC\tB\nC\t-\tNA\nB\tNA\t-\n",
        )

    def test_single_group(self):
        data = self.apply(visible=["C"])
        self.assertEqual(data["coverage-selected.tsv"], b"group\tC\nC\t-\n")

    def test_reordered_all(self):
        data = self.apply(visible=["C", "B", "A"])
        self.assertEqual(
            data["coverage-selected.tsv"],
            b"group\tC\tB\tA\nC\t-\tNA\t0.2\nB\tNA\t-\t0.5\nA\t0.05\t0.4\t-\n",
        )

    def test_svg_matches_selected_matrix(self):
        from xml.etree import ElementTree

        z = self.apply(visible=["C", "B", "A"])
        svg = ElementTree.fromstring(z["coverage-selected.svg"])
        self.assertEqual(
            [node.text for node in svg.findall(".//{*}text[@data-axis='row']")],
            ["C", "B", "A"],
        )
        self.assertEqual(
            [node.text for node in svg.findall(".//{*}text[@data-axis='column']")],
            ["C", "B", "A"],
        )
        cells = svg.findall(".//{*}g[@data-value]")
        values = [
            x
            for line in z["coverage-selected.tsv"].decode().splitlines()[1:]
            for x in line.split("\t")[1:]
        ]
        self.assertEqual([cell.get("data-value") for cell in cells], values)
        self.assertEqual(len([c for c in cells if c.get("data-marked") == "true"]), 5)
        self.assertIn("20.0%", "".join(cells[2].itertext()))
        self.assertIn("5.0%", "".join(cells[6].itertext()))
        self.assertIn(b"coverage-selected.svg", z["coverage-matrix.html"])

    def test_single_visible_hides_other_highlights(self):
        from xml.etree import ElementTree

        data = self.apply(visible=["A"], highlighted=["B", "C"])
        svg = ElementTree.fromstring(data["coverage-selected.svg"])
        (cell,) = svg.findall(".//{*}g[@data-value]")
        self.assertEqual(
            (cell.get("data-marked"), cell.get("data-value")), ("false", "-")
        )
        self.assertNotIn("coverage-selected.svg", self.invoke(65))

    def test_svg_keeps_missing_separate(self):
        from xml.etree import ElementTree

        data = self.apply(visible=["C", "B"])
        svg = ElementTree.fromstring(data["coverage-selected.svg"])
        values = [
            node.get("data-value") for node in svg.findall(".//{*}g[@data-value]")
        ]
        self.assertEqual(["-", "NA", "NA", "-"], values)

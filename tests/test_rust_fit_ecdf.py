"""Empirical ranks in imported numeric reports."""

from unittest import TestCase
from xml.etree import ElementTree

import test_rust_review_explorer as explorer
import test_rust_three_reports as three


class Empirical(TestCase):
    setUp = three.Reports.setUp
    invoke = three.Reports.invoke
    check_table = explorer.Explorer.check_table

    def test_ties_and_endpoints(self):
        (self.root / "values.csv").write_text(
            "ks_average\n0.1\n0.4\n0.2\n0.4\n0.6\n0.8\n"
        )
        data = self.invoke(67)
        self.check_table(data, "fit-ecdf")
        rows = three.rows(data, "fit-ecdf.tsv")
        self.assertEqual(
            [list(r.values()) for r in rows],
            [
                ["0.2", "1", "0", "1", "3", "0.0", "0.25"],
                ["0.4", "2", "1", "3", "1", "0.25", "0.75"],
                ["0.6", "1", "3", "4", "0", "0.75", "1.0"],
            ],
        )
        svg = ElementTree.fromstring(data["fit-ecdf.svg"])
        self.assertEqual((svg.get("width"), svg.get("height")), ("8in", "5in"))
        self.assertIn(
            b"M100 515H100V415.0000H505V215.0000H910V115.0000", data["fit-ecdf.svg"]
        )

    def test_flat_input(self):
        (self.root / "values.csv").write_text("ks_average\n0.3\n0.3\n")
        (row,) = three.rows(self.invoke(67), "fit-ecdf.tsv")
        self.assertEqual((row["count"], row["below"], row["above"]), ("2", "0", "0"))

    def test_independent_of_fit_and_bins(self):
        data = self.invoke(67)
        (self.root / "settings.conf").write_text(three.CONFIG.replace("12", "24"))
        other = self.invoke(
            67, "--peak-fit gaussian --fit-config settings.conf --review-details"
        )
        self.assertNotEqual(data["histogram.tsv"], other["histogram.tsv"])
        for ext in ["html", "tsv", "svg"]:
            key = "fit-ecdf." + ext
            self.assertEqual(data[key], other[key])
        self.assertNotIn(
            "fit-ecdf.tsv", self.invoke(67, "--peak-fit histogram --fit-series average")
        )

    def test_narrow_axis(self):
        (self.root / "values.csv").write_text("ks_average\n0.200000001\n0.200000002\n")
        (self.root / "settings.conf").write_text(
            three.CONFIG.replace("0.2,0.6", "0.2,0.200000005")
        )
        svg = self.invoke(67)["fit-ecdf.svg"].decode()
        self.assertIn("Ks − 0.2", svg)
        self.assertIn("5.000e-9", svg)

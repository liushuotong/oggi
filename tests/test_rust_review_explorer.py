"""Round trips for offline review pages and report-only summaries."""

import base64
import re
import unittest
from zipfile import ZipFile

import test_rust_three_reports as three
from test_rust_instrument_qc import fixture
from test_rust_review_details import examples, run


class Explorer(unittest.TestCase):
    setUp = three.Reports.setUp
    invoke = three.Reports.invoke

    def check_table(self, files, stem):
        html = files[f"{stem}.html"]
        encoded = re.search(rb'<script id="source" [^>]+>([^<]+)</script>', html)
        self.assertIsNotNone(encoded)
        self.assertEqual(
            base64.b64decode(encoded[1], validate=True), files[f"{stem}.tsv"]
        )
        self.assertIn(b'id="save"', html)

    def test_full_data(self):
        cases = examples(self.root)
        for i, spec in cases.items():
            with self.subTest(row=i):
                self.check_table(run(self.root, spec, f"{i}.zip"), "review-details")

    def test_long_table_and_markup(self):
        cases = examples(self.root)
        (self.root / "counts.tsv").write_text(
            "item\tA\tB\n"
            + "".join(f"item{x}\t1\t0\n" for x in range(510))
            + '</script><x>&"value"\t0\t1\n'
        )
        data = run(self.root, cases[65], "long.zip")
        self.check_table(data, "review-details")
        self.assertNotIn(b"</script><x>", data["review-details.html"])
        self.assertIn(b"item509", data["review-details.tsv"])

    def test_agreement(self):
        data = self.invoke(21)
        for stem in ["qc-bands", "qc-agreement"]:
            self.check_table(data, stem)
        metrics = {r["metric"]: r for r in three.rows(data, "qc-agreement.tsv")}
        self.assertEqual(metrics["qv20"]["agreement_fraction"], "0.5")
        self.assertEqual(metrics["crl"]["no_value"], "1")
        self.assertEqual(metrics["crl"]["comparable"], "1")
        self.assertEqual(metrics["trace"]["agree"], "2")

    def test_missing_not_zero(self):
        with ZipFile(self.root / "qc.zip", "w") as z:
            z.writestr(
                "x.ab1", fixture(omit=((b"QV20", 1), (b"QV20", 2), (b"CRLn", 2)))
            )
        data = self.invoke(21)
        metrics = {r["metric"]: r for r in three.rows(data, "qc-agreement.tsv")}
        self.assertEqual(metrics["qv20"]["neither"], "1")
        self.assertEqual(metrics["qv20"]["agreement_fraction"], "")
        self.assertEqual(metrics["crl"]["no_instrument_flag"], "1")

    def test_cumulative(self):
        data = self.invoke(67)
        self.check_table(data, "fit-cumulative")
        bins = three.rows(data, "fit-cumulative.tsv")
        self.assertEqual(len(bins), 12)
        self.assertEqual(
            [x["right_inclusive"] for x in bins], ["false"] * 11 + ["true"]
        )
        self.assertEqual([int(x["cumulative_count"]) for x in bins][-1], 3)
        self.assertEqual(float(bins[-1]["cumulative_fraction"]), 1)
        self.assertEqual(sum(int(x["count"]) == 0 for x in bins), 9)

    def test_matrix_export(self):
        data = self.invoke(65)
        self.assertIn(b'id="exportView"', data["coverage-matrix.html"])
        self.assertIn(b'data-value="0.4"', data["coverage-matrix.html"])
        self.assertIn(b"<td>NA</td>", data["coverage-matrix.html"])

    def test_types_with_missing_values(self):
        data = self.invoke(21)
        self.assertIn(b'id="kinds" hidden>ttiiitttt</span>', data["qc-bands.html"])
        self.assertIn(b'id="metric"', data["qc-bands.html"])

    def test_types_include_late_text(self):
        cases = examples(self.root)
        (self.root / "counts.tsv").write_text(
            "item\tA\tB\n" + "".join(f"{x}\t1\t0\n" for x in range(550)) + "zzz\t2\t1\n"
        )
        data = run(self.root, cases[65], "types.zip")
        self.assertIn(
            b'id="kinds" hidden>tiiiiiffft</span>', data["review-details.html"]
        )

    def test_decimal_types(self):
        data = self.invoke(67)
        self.assertIn(b'id="kinds" hidden>fiiiiff</span>', data["fit-ecdf.html"])

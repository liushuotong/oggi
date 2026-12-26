"""Cross-tabulate existing verdicts without changing source records."""

from unittest import TestCase
from zipfile import ZipFile

import test_rust_review_explorer as explorer
import test_rust_three_reports as three
from test_rust_instrument_qc import fixture


class CrossTable(TestCase):
    setUp = three.Reports.setUp
    invoke = three.Reports.invoke
    check_table = explorer.Explorer.check_table

    def test_sample_reconciliation(self):
        data = self.invoke(21)
        for stem in ("qc-matrix", "qc-samples"):
            self.check_table(data, stem)
        a, b = three.rows(data, "qc-samples.tsv")
        self.assertEqual((a["agree"], a["disagree"], a["unavailable"]), ("3", "0", "0"))
        self.assertEqual((b["agree"], b["disagree"], b["unavailable"]), ("1", "1", "1"))
        self.assertEqual(
            (b["conflicting_metrics"], b["unavailable_metrics"]), ("qv20", "crl")
        )
        self.assertNotIn("qc-matrix.tsv", self.invoke(21, "--instrument-qc"))

    def test_all_cells_and_totals(self):
        with ZipFile(self.root / "qc.zip", "w") as z:
            for i, flag in enumerate([b"Pass", b"Check", b"Fail", None, b"X"]):
                for j, value in enumerate([3, 2, 1, None, -1]):
                    omit = [
                        (b"QV20", k) for k, v in [(1, value), (2, flag)] if v is None
                    ]
                    z.writestr(
                        f"unique{i}-{j}.abi",
                        fixture(value or 0, flag or b"Pass", omit=omit),
                    )
        data = self.invoke(21, "--instrument-qc --hide-names --qc-bands qv20:2:3")
        rows = three.rows(data, "qc-matrix.tsv")
        self.assertEqual(
            [r["instrument"] for r in rows],
            ["Pass", "Check", "Fail", "missing", "invalid"],
        )
        for row in rows:
            self.assertEqual(list(row.values())[2:], ["1"] * 5 + ["5"])
        (stats,) = three.rows(data, "qc-agreement.tsv")
        self.assertEqual(
            [stats[k] for k in ["agree", "disagree", "comparable"]], ["3", "6", "9"]
        )
        for key in ["qc-samples.tsv", "qc-matrix.tsv"]:
            self.assertNotIn(b"unique", data[key])
            self.assertNotIn(b"private-note", data[key])

    def test_unreadable_kept(self):
        with ZipFile(self.root / "qc.zip", "w") as z:
            z.writestr("a.abi", fixture())
            z.writestr("b.abi", b"broken")
        data = self.invoke(
            21, "--instrument-qc --allow-partial --qc-bands trace:26:30,qv20:2:3"
        )
        self.assertEqual(
            sorted(
                r["unavailable_metrics"] for r in three.rows(data, "qc-samples.tsv")
            ),
            ["", "qv20,trace"],
        )
        self.assertEqual(
            sum(int(r["total"]) for r in three.rows(data, "qc-matrix.tsv")), 4
        )

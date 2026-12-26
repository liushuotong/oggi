"""Check the embedded all-row baseline against independent TSV statistics."""

import base64
import csv
import io
import json
import re
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_rust_review_details import examples, run


class Columns(TestCase):
    def check_baseline(self, files):
        html = files["review-details.html"]
        match = re.search(rb'<span id="baseline" hidden>([^<]+)</span>', html)
        self.assertIsNotNone(match)
        stats = json.loads(base64.b64decode(match[1], validate=True))
        rows = list(
            csv.reader(
                io.StringIO(files["review-details.tsv"].decode()), delimiter="\t"
            )
        )
        self.assertEqual(len(stats), len(rows[0]))
        for col, (present, zeros, lo, hi) in enumerate(stats):
            items = [row[col] for row in rows[1:] if row[col]]
            self.assertEqual(present, len(items))
            if not items or lo is None:
                self.assertEqual((zeros, lo, hi), (None, None, None))
                continue
            nums = list(map(Decimal, items))
            self.assertEqual(zeros, nums.count(0))
            self.assertEqual((Decimal(lo), Decimal(hi)), (min(nums), max(nums)))
        self.assertIn(b'id="columnSummary"', html)

    def test_all_eleven_entries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, spec in examples(root).items():
                with self.subTest(row=key):
                    self.check_baseline(run(root, spec, f"{key}.zip"))

    def test_beyond_preview(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = examples(root)[65]
            (root / "counts.tsv").write_text(
                "item\tA\tB\n"
                + "".join(f"row{x}\t1\t1\n" for x in range(510))
                + "last\t0\t91\n"
            )
            self.check_baseline(run(root, spec, "long.zip"))


class Figures(TestCase):
    def check_figures(self, files, names):
        html = files["figures.html"]
        self.assertIn(b'id="png"', html)
        self.assertIn(b'id="printChart"', html)
        self.assertEqual(
            [
                base64.b64decode(v, validate=True)
                for v in re.findall(rb'data:image/svg\+xml;base64,([^"]+)', html)
            ],
            [files[name] for name in names],
        )

    def test_figures(self):
        import test_rust_coverage_view as matrix

        case = matrix.View()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.check_figures(case.apply(), ["coverage-selected.svg"])
        self.check_figures(case.invoke(67), ["ks-fit.svg", "fit-ecdf.svg"])
        sample = examples(case.root)[21]
        self.check_figures(run(case.root, sample, "one.zip"), ["S0001/quality.svg"])

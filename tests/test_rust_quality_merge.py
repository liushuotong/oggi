"""Compare independent archived quality reports under common rules."""
import csv
import io
import unittest
from zipfile import ZipFile

import test_rust_quality_recheck as q


@unittest.skipUnless(q.executable(), "requires Rust")
class Merge(unittest.TestCase):
    setUp = q.Recheck.setUp
    call = q.Recheck.call
    files = q.Recheck.files
    altered = q.Recheck.altered

    def pair(self):
        left = self.call(self.src, "--quality-cutoff", "0")
        with ZipFile(self.src, "w") as z:
            z.writestr("private-A.ab1", q.abif([40, 10, 40]))
            z.writestr("private-B.abi", b"invalid")
        right = self.call(self.src, "--allow-partial", "--quality-cutoff", "255")
        return left, right

    def merge(self, *opts):
        a, b = self.pair()
        return self.call(a, "--merge-quality", str(b), *opts)

    def rows(self, reports, key):
        return list(csv.reader(io.StringIO(reports[key].decode()), delimiter="\t"))[1:]

    def test_rates(self):
        reports = self.files(self.merge("--review-min-percent", "70"))
        self.assertEqual(self.rows(reports, "batches.tsv"), [
            ["A", "0", "20", "2", "0", "1", "7", "4", "57.142857"],
            ["B", "255", "20", "2", "1", "1", "3", "2", "66.666667"],
        ])
        self.assertIn(b'batches.html', reports['index.html'])
        self.assertEqual(self.rows(reports, 'summary.tsv')[0][-1], '6')

    def test_ids(self):
        reports = self.files(self.merge())
        ids = self.rows(reports, 'sources.tsv')
        self.assertEqual(ids[2][:3], ["S0003", "B", "S0001"])
        self.assertEqual(ids[3], ["S0004", "B", "S0002", "unreadable", "unreadable"])
        self.assertEqual(reports["samples.tsv"].count(b"private-A.ab1"), 2)

    def test_mask(self):
        reports = self.files(self.merge("--hide-names"))
        self.assertNotIn(b"private", b"".join(reports.values()))

    def test_replay(self):
        first = self.merge("--profile-width", "1", "--quality-grid")
        later = self.files(self.call(first, "--profile-width", "1", "--quality-grid"))
        for k in ("samples.tsv", "summary.tsv", "review.tsv", "grid.tsv"):
            self.assertEqual(later[k], self.files(first)[k])

    def test_invalid_right(self):
        a, b = self.pair()
        for bad in (a, self.src, self.altered(self.files(b), "summary.tsv", b"wrong")):
            with self.assertRaises(SystemExit):
                self.call(a, "--merge-quality", str(bad))
            self.assertFalse(self.out.exists())

    def test_requires_recheck(self):
        a, b = self.pair()
        with self.assertRaises(SystemExit):
            self.call(self.src, "--merge-quality", str(b))

    def test_cutoffs(self):
        out = self.files(self.merge("--quality-cutoff", "255"))
        self.assertEqual([r[-1] for r in self.rows(out, 'batches.tsv')], ["0.000000"] * 2)

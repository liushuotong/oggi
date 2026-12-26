"""Checks on archived numeric quality scores, including masked and missing files."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable
from test_rust_imports import abif


@unittest.skipUnless(executable(), "requires Rust")
class Recheck(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.i = 0
        self.src = self.root / "raw.zip"
        with ZipFile(self.src, "w") as z:
            z.writestr("private-A.ab1", abif([25, 30, 9, 30, 25], 1))
            z.writestr("private-C.abi", abif([0, 1]))

    def call(self, path, *flags):
        self.i += 1
        self.out = self.root / f"{self.i}.zip"
        opts = [] if path == self.src else ["--recheck-report"]
        args = command_parser("abif-quality").parse_args(
            ["--input", str(path), "-o", str(self.out), *opts, *flags]
        )
        args.func(args)
        return self.out

    def files(self, path):
        with ZipFile(path) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_recheck_matches_raw(self):
        flags = ["--quality-cutoff", "30", "--review-min-percent", "50",
                 "--quality-grid", "--profile-width", "2"]
        expected = self.files(self.call(self.src, *flags))
        actual = self.files(self.call(self.call(self.src), *flags))
        for key in expected.keys() - {"index.html"}:
            self.assertEqual(actual[key], expected[key], key)
        self.assertIn(b"S0001\treadable\treview\t20\t30\t4\t2\t-2\t2\t1\t-1", actual["changes.tsv"])

    def test_repeated(self):
        first = self.call(self.src, "--review-min-percent", "90")
        second = self.call(first, "--review-min-percent", "80")
        third = self.files(self.call(second, "--review-min-percent", "90"))
        self.assertEqual(third["review.tsv"], self.files(first)["review.tsv"])
        self.assertIn(b"meets_rules\treview", third["changes.tsv"])

    def test_unreadable(self):
        with ZipFile(self.src, "a") as z:
            z.writestr("private-B.ab1", b"bad")
        z = self.files(self.call(self.call(self.src, "--allow-partial"), "--hide-names"))
        self.assertIn(b"S0002\tunreadable\tunreadable", z["changes.tsv"])
        self.assertIn("S0003/quality.tsv", z)
        self.assertNotIn(b"private", b"".join(z.values()))

    def test_masked(self):
        z = self.files(self.call(self.call(self.src, "--hide-names")))
        self.assertNotIn(b"private", b"".join(z.values()))

    def test_unavailable_trace(self):
        z = self.files(self.call(self.call(self.src, "--allow-partial", "--traces")))
        self.assertIn(b"missing_trace", z["review.tsv"])
        self.assertFalse(any(k.endswith("/index.html") for k in z))

    def test_incompatible(self):
        old = self.call(self.src)
        for flag in ("--traces", "--compare-revisions", "--allow-partial"):
            with self.assertRaises(SystemExit):
                self.call(old, flag)

    def test_extremes(self):
        old = self.call(self.src, "--quality-cutoff", "255")
        z = self.files(self.call(old, "--quality-cutoff", "0"))
        self.assertIn(b"255\t0\t0\t5\t5\t0\t5\t5", z["changes.tsv"])

    def altered(self, old, key, value):
        p = self.root / "altered.zip"
        with ZipFile(p, "w") as z:
            for k, v in {**old, key: value}.items():
                if v is not None:
                    z.writestr(k, v)
        return p

    def test_integrity(self):
        old = self.files(self.call(self.src, "--allow-partial"))
        for key in ("summary.tsv", "samples.tsv", "review.tsv", "S0001/quality.tsv"):
            with self.assertRaises(SystemExit):
                self.call(self.altered(old, key, old[key].splitlines(True)[0]))
            self.assertFalse(self.out.exists())
        for key, value in (("S0001/quality.tsv", None), ("S0003/quality.tsv", b"bad"), ("../bad", b"x")):
            with self.assertRaises(SystemExit):
                self.call(self.altered(old, key, value))

    def test_bad_score(self):
        old = self.files(self.call(self.src))
        key = "S0001/quality.tsv"
        for repl in (b"1\t26", b"2\t25", b"1\t256"):
            with self.assertRaises(SystemExit):
                self.call(self.altered(old, key, old[key].replace(b"1\t25", repl)))

    def test_ignore_archived_ui(self):
        old = self.files(self.call(self.src))
        z = self.files(self.call(self.altered(old, "index.html", b"untrusted")))
        self.assertNotIn(b"untrusted", b"".join(z.values()))

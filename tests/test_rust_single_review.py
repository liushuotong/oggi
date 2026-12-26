"""One-file reviews share the ZIP reader's output contract and expansion limits."""

import gzip
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable
from test_rust_imports import abif, trace_fixture


@unittest.skipUnless(executable(), "requires Rust")
class SingleReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.out = self.d / "out.zip"
        self.data = trace_fixture(original=([1, 3, 5], [12, 22, 32]))
        self.source = self.d / "private.ABI.GZ"
        self.source.write_bytes(gzip.compress(self.data))

    def call(self, path, *options):
        args = command_parser("abif-quality").parse_args(
            ["--input", str(path), *options, "-o", str(self.out)]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            files = {k: z.read(k) for k in z.namelist()}
        self.out.unlink()
        return files

    def pack(self, items):
        path = self.d / "input.zip"
        with ZipFile(path, "w") as z:
            for k, v in items:
                z.writestr(k, v)
        return path

    def test_review_parity(self):
        flags = [
            "--traces",
            "--compare-revisions",
            "--profile-width",
            "2",
            "--quality-grid",
            "--quality-cutoff",
            "30",
            "--review-min-percent",
            "75",
        ]
        direct = self.call(self.source, "--single-review", *flags)
        self.assertIn(b"below_percent", direct["review.tsv"])
        self.assertIn("grid.html", direct)
        self.assertIn("S0001/revisions.tsv", direct)
        self.assertEqual(
            direct,
            self.call(
                self.pack([(self.source.name, self.source.read_bytes())]), *flags
            ),
        )

    def test_simple_gzip(self):
        path = self.d / "plain.ab1"
        path.write_bytes(self.data)
        self.assertEqual(
            self.call(path, "--traces", "--compare-revisions"),
            self.call(self.source, "--traces", "--compare-revisions"),
        )

    def test_replay_and_mask(self):
        result = self.call(
            self.source, "--single-review", "--hide-names", "--review-min-run", "4"
        )
        self.assertNotIn(b"private", b"".join(result.values()))
        old = self.pack(result.items())
        new = self.call(old, "--recheck-report", "--review-min-run", "2")
        self.assertIn(b"meets_rules", new["review.tsv"])
        self.assertEqual(new["S0001/quality.tsv"], result["S0001/quality.tsv"])
        self.assertIn("changes.tsv", new)

    def test_qual_filename(self):
        path = self.d / "=private.qual.gz"
        path.write_bytes(gzip.compress(b">secret-title\n10 20 30\n"))
        result = self.call(path, "--single-review")
        self.assertIn(b"./=private.qual.gz", result["samples.tsv"])
        self.assertIn("review.tsv", result)
        self.assertNotIn(b"secret-title", b"".join(result.values()))

    def test_mixed_batch(self):
        path = self.pack(
            [
                ("a.ab1.gz", gzip.compress(self.data)),
                ("b.abi.gz", gzip.compress(abif([10, 20]))),
                ("c.qual.gz", gzip.compress(b">x\n11 22\n>y\n33 44\n")),
            ]
        )
        report = self.call(path, "--qual-batch", "--traces", "--allow-partial")
        self.assertEqual(len(report["samples.tsv"].splitlines()), 5)
        self.assertEqual(report["review.tsv"].count(b"missing_trace"), 3)
        self.assertIn("S0001/index.html", report)

    def test_invalid_combinations(self):
        for flag in ("--qual-batch", "--recheck-report"):
            with self.assertRaises(SystemExit):
                self.call(self.source, "--single-review", flag)
        for path in [self.d / "a.qual", self.d / "a.zip", self.d / "a.txt"]:
            path.write_bytes(b">x\n30\n")
            with self.assertRaises(SystemExit):
                self.call(path, "--single-review", "--traces")
        self.assertFalse(self.out.exists())

    def test_broken_gzip(self):
        data = self.source.read_bytes()[:-2]
        self.source.write_bytes(data)
        with self.assertRaises(SystemExit):
            self.call(self.source, "--single-review")
        archive = self.pack([("a.ab1", self.data), ("b.ab1.gz", data)])
        with self.assertRaises(SystemExit):
            self.call(archive, "--allow-partial")
        self.assertFalse(self.out.exists())

    def test_expansion_limit(self):
        self.source.write_bytes(
            gzip.compress(self.data + b"0" * (32 << 20), compresslevel=1)
        )
        with self.assertRaisesRegex(SystemExit, "32 MiB"):
            self.call(self.source)
        with self.assertRaisesRegex(SystemExit, "32 MiB"):
            self.call(
                self.pack([("a.abi.gz", self.source.read_bytes())]), "--allow-partial"
            )
        self.assertFalse(self.out.exists())

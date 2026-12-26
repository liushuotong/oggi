import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable
from test_rust_imports import trace_fixture


@unittest.skipUnless(executable(), "requires Rust")
class QualTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / "sample.QUAL"
        self.out = self.src.with_name("report.zip")
        self.src.write_bytes(b">hidden-id description\r\n0 19 20\r\n\t30 255\n")

    def invoke(self, *flags):
        args = command_parser("abif-quality").parse_args(
            ["--input", str(self.src), "-o", str(self.out), *flags]
        )
        args.func(args)
        return ZipFile(self.out)

    def test_scores(self):
        with self.invoke() as z:
            rows = z.read("quality.tsv").splitlines()[1:]
            self.assertEqual([int(r.split()[1]) for r in rows], [0, 19, 20, 30, 255])
            self.assertNotIn(b"hidden-id", b"".join(map(z.read, z.namelist())))
            self.assertNotIn("index.html", z.namelist())

    def test_invalid(self):
        for data in ("", "10", ">\n1", ">x", ">x\n1\n>y\n2", ">x\n-1", ">x\n256", ">x\n1.2", ">x\n1 3a"):
            self.src.write_text(data)
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.invoke()
            self.assertFalse(self.out.exists())

    def test_limits(self):
        for data in (b"0 " * 1000001, b"1" + b" " * 8388608):
            self.src.write_bytes(b">x\n" + data)
            with self.assertRaises(SystemExit):
                self.invoke()

    def test_missing_signal(self):
        for flag in ("--traces", "--compare-revisions"):
            with self.assertRaises(SystemExit):
                self.invoke(flag)

    def test_mixed(self):
        raw = self.src.read_bytes()
        self.src = self.src.with_suffix(".zip")
        with ZipFile(self.src, "w") as z:
            z.writestr("a.ab1", trace_fixture())
            z.writestr("extra/b.Qual", raw)
        with self.assertRaises(SystemExit):
            self.invoke("--traces")
        with self.invoke("--allow-partial", "--traces", "--hide-names", "--compare-revisions", "--profile-width", "2", "--quality-grid") as z:
            self.assertIn(b"unavailable", z.read("review.tsv"))
            self.assertEqual(len(z.read("samples.tsv").splitlines()), 3)
            self.assertIn("grid.tsv", z.namelist())
            for secret in (b"hidden-id", b"b.Qual"):
                self.assertNotIn(secret, b"".join(map(z.read, z.namelist())))
        self.src = self.out
        self.out = self.src.with_name("second.zip")
        with self.invoke("--recheck-report") as z:
            self.assertEqual(len(z.read("samples.tsv").splitlines()), 3)

    def test_batch_compressed(self):
        import gzip
        self.src = self.src.with_suffix(".QUAL.GZ")
        self.src.write_bytes(gzip.compress(b"\xef\xbb\xbf>hidden-id\r\n1 40\r\n>hidden-id\r\n20\r\n30 25"))
        with self.invoke("--qual-batch", "--profile-width", "2", "--quality-grid") as z:
            self.assertIn("grid.tsv", z.namelist())
            self.assertIn(b"S0001\trecord-0001\t2\t20.500000", z.read("samples.tsv"))
            self.assertIn(b"S0002\trecord-0002\t3\t25.000000", z.read("samples.tsv"))
            self.assertNotIn(b"hidden-id", b"".join(map(z.read, z.namelist())))
        self.src = self.out
        self.out = self.src.with_name("recheck.zip")
        with self.invoke("--recheck-report", "--review-min-run", "2") as z:
            self.assertEqual(len(z.read("review.tsv").splitlines()), 3)

    def test_batch_partial(self):
        self.src.write_text(">first\n10 20\n>bad\n10 x\n>third\n30 40\n")
        with self.assertRaisesRegex(SystemExit, "S0002"):
            self.invoke("--qual-batch")
        self.assertFalse(self.out.exists())
        with self.invoke("--qual-batch", "--allow-partial", "--hide-names") as z:
            self.assertIn(b"S0002\t\tunreadable", z.read("review.tsv"))
            self.assertIn(b"S0003\t\t2\t35.000000", z.read("samples.tsv"))
            self.assertNotIn(b"record-0001", z.read("samples.tsv"))

    def test_batch_guards(self):
        for flag in ("--traces", "--compare-revisions", "--recheck-report"):
            with self.assertRaisesRegex(SystemExit, "qual-batch"):
                self.invoke("--qual-batch", flag)
        self.src = self.src.with_suffix(".ab1")
        self.src.write_bytes(b"not a qual file")
        with self.assertRaisesRegex(SystemExit, "qual-batch"):
            self.invoke("--qual-batch")

    def test_batch_invalid(self):
        for data in ("", "10\n>x\n10", ">a\n>b\n", ">a\n1\n" * 513):
            self.src.write_text(data)
            with self.subTest(length=len(data)), self.assertRaises(SystemExit):
                self.invoke("--qual-batch", "--allow-partial")
            self.assertFalse(self.out.exists())

    def test_single_compressed(self):
        import gzip
        raw = self.src.read_bytes()
        self.src = self.src.with_suffix(".qual.gz")
        self.src.write_bytes(gzip.compress(raw))
        with self.invoke() as z:
            self.assertEqual(len(z.read("quality.tsv").splitlines()), 6)

    def test_batch_compression_error(self):
        import gzip
        self.src = self.src.with_suffix(".qual.gz")
        self.src.write_bytes(gzip.compress(b">a\n10\n>b\n20\n")[:-3])
        with self.assertRaises(SystemExit):
            self.invoke("--qual-batch", "--allow-partial")
        self.assertFalse(self.out.exists())

    def mixed_archive(self, members):
        self.src = self.src.with_suffix(".zip")
        with ZipFile(self.src, "w") as z:
            for name, data in members:
                z.writestr(name, data)

    def test_split_mixed_order_and_replay(self):
        import gzip
        raw = b">secret\n10 20\n>secret\n30 40\n"
        self.mixed_archive([("z.abi", trace_fixture()), ("b.qual", raw),
                            ("a/x.QUAL.GZ", gzip.compress(raw))])
        with self.assertRaises(SystemExit):
            self.invoke()
        with self.invoke("--qual-batch", "--quality-grid", "--profile-width", "2") as z:
            samples = z.read("samples.tsv")
            self.assertIn(b"S0001\ta/x.QUAL.GZ#record-0001\t2\t15.000000", samples)
            self.assertIn(b"S0004\tb.qual#record-0002\t2\t35.000000", samples)
            self.assertIn(b"S0005\tz.abi\t3\t30.000000", samples)
            self.assertNotIn(b"secret", b"".join(map(z.read, z.namelist())))
        self.src = self.out
        self.out = self.src.with_name("recheck.zip")
        with self.invoke("--recheck-report") as z:
            self.assertEqual(samples, z.read("samples.tsv"))

    def test_split_mixed_signals(self):
        self.mixed_archive([("a.ab1", trace_fixture(original=((1, 3, 5), (10, 20, 30)))),
                            ("b.qual", b">secret\n19\n>secret\n22")])
        with self.assertRaises(SystemExit):
            self.invoke("--qual-batch", "--traces")
        with self.invoke("--qual-batch", "--traces", "--compare-revisions",
                         "--allow-partial", "--hide-names") as z:
            self.assertIn("S0001/revisions.tsv", z.namelist())
            self.assertNotIn("S0002/revisions.tsv", z.namelist())
            self.assertEqual(z.read("review.tsv").count(b"unavailable"), 2)
            output = b"".join(map(z.read, z.namelist()))
            for token in (b"b.qual", b"secret", b"record-000", b"a.ab1"):
                self.assertNotIn(token, output)

    def test_split_mixed_invalid_record(self):
        self.mixed_archive([("a.qual", b">a\n10\n>b\nx\n>c\n20"), ("b.ab1", trace_fixture())])
        with self.assertRaisesRegex(SystemExit, "S0002"):
            self.invoke("--qual-batch")
        with self.invoke("--qual-batch", "--allow-partial") as z:
            self.assertIn(b"S0002\ta.qual#record-0002\tunreadable", z.read("review.tsv"))
            self.assertIn(b"S0003\ta.qual#record-0003", z.read("samples.tsv"))
            self.assertIn(b"S0004\tb.ab1", z.read("samples.tsv"))

    def test_split_mixed_count(self):
        for name in ("a.abi", "z.ab1"):
            self.mixed_archive([(name, trace_fixture()), ("b.qual", b">x\n10\n" * 512)])
            with self.assertRaisesRegex(SystemExit, "512"):
                self.invoke("--qual-batch", "--allow-partial")
            self.assertFalse(self.out.exists())

    def test_split_mixed_bad_gzip(self):
        import gzip
        for bad in (b"invalid", gzip.compress(b">s\n10\n")[:-2]):
            self.mixed_archive([("a.abi", trace_fixture()), ("b.qual.gz", bad)])
            with self.assertRaises(SystemExit):
                self.invoke("--qual-batch", "--allow-partial")
            self.assertFalse(self.out.exists())

    def test_split_mixed_missing_header(self):
        self.mixed_archive([("a.abi", trace_fixture()), ("b.qual", b"10\n>x\n30")])
        with self.assertRaisesRegex(SystemExit, "header"):
            self.invoke("--qual-batch", "--allow-partial")

    def test_split_mixed_recheck_conflict(self):
        self.mixed_archive([("a.qual", b">x\n30")])
        with self.assertRaisesRegex(SystemExit, "qual-batch"):
            self.invoke("--qual-batch", "--recheck-report")

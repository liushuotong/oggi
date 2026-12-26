"""Local BLAT contracts, including invalid backend output."""

import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

ROW = "5\t0\t0\t0\t0\t0\t0\t0\t+\tx\t5\t0\t5\tc\t20\t4\t9\t1\t5,\t0,\t4,\n"


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Blat(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="本地 测试 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "result"
        self.ref = self.root / "target.fa"
        self.ref.write_text(">c\n" + "A" * 20 + "\n")
        self.src = self.root / "query.fa.gz"
        self.src.write_bytes(gzip.compress(b">x\nAAAAA\n>y\nCCCCC\n"))

    def invoke(
        self, row=ROW, *, report=False, reference=True, missing=False, fail=False
    ):
        exe = self.root / "blat"
        exe.write_text(
            "#!/bin/sh\nset -eu\n"
            + ("exit 3\n" if fail else "")
            + 'test "$1" = target.fa && test "$2" = query.fa || exit 1\n'
            + "cat >hits.psl <<'END'\n"
            + row
            + "END\n"
        )
        exe.chmod(0o755)
        argv = ["--input", str(self.src), "-o", str(self.dest)]
        if reference:
            argv += ["--reference", str(self.ref)]
        if report:
            argv += ["--report"]
        args = command_parser("psl-summary").parse_args(argv)
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            return_value=None if missing else str(exe),
        ):
            args.func(args)

    def test_direct(self):
        self.invoke()
        self.assertEqual(self.dest.read_text(), ROW)

    def test_report(self):
        self.invoke(report=True)
        with ZipFile(self.dest) as z:
            self.assertEqual(z.read("hits.psl"), ROW.encode())
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1:], [b"x\t1\t1\t5", b"y\t0\t0\t0"]
            )

    def test_empty_result(self):
        self.invoke("", report=True)
        with ZipFile(self.dest) as z:
            self.assertEqual(z.read("hits.psl"), b"")
            self.assertIn(b"x\t0\t0\t0", z.read("summary.tsv"))

    def test_invalid_backend(self):
        for before, after in [
            ("\tx\t", "\tz\t"),
            ("\tc\t", "\tz\t"),
            ("5,", "4,"),
            ("0,", "3,"),
            ("4,", "99,"),
            ("5\t0\t0", "4\t0\t0"),
            ("1\t5,", "2\t5,"),
        ]:
            with self.subTest(after=after), self.assertRaises(SystemExit):
                self.invoke(ROW.replace(before, after))
            self.assertFalse(self.dest.exists())

    def test_invalid_input(self):
        for text in [">c\nA\n>c\nC\n", ">c\nX\n", "not a sequence\n"]:
            self.ref.write_text(text)
            with self.assertRaises(SystemExit):
                self.invoke()

    def test_dependency(self):
        for options in [
            {"missing": True},
            {"fail": True},
            {"reference": False, "report": True},
        ]:
            with self.assertRaises(SystemExit):
                self.invoke(**options)

    def test_native_header(self):
        header = (
            "psLayout version 3\n\nmatch\tblockSizes\n \tmatch\tcount\n"
            + "-" * 30
            + "\n"
        )
        self.src.write_bytes(gzip.compress((header + ROW).encode()))
        self.invoke(reference=False, missing=True)
        self.assertIn("x\t1\t1\t5", self.dest.read_text())

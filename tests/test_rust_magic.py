"""BWA contracts with local, deterministic backend doubles."""

import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_suite import sources
from oggi.plugins.rust_tables import executable

HEADER = "@HD\tVN:1.6\n@SQ\tSN:chrA\tLN:8\n"
ONE = "r\t0\tchrA\t2\t60\t4M\t*\t0\t0\tACGT\tIIII\n"
TWO = (
    "r\t77\t*\t0\t0\t*\t*\t0\t0\tACGT\tIIII\nr\t141\t*\t0\t0\t*\t*\t0\t0\tTGCA\tIIII\n"
)


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Bwa(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="BWA 测试 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "ref.fa").write_text(">chrA\nAACGTTTT\n")
        (self.root / "reads.fa").write_text(">r\nACGT\n")
        (self.root / "mates.fa").write_text(">r\nTGCA\n")

    def run_map(
        self, *, data=HEADER + ONE, paired=False, index=":", mem=":", report=False
    ):
        exe = self.root / "bwa-mem2"
        exe.write_text(
            """#!/bin/sh
set -eu
if [ "$1" = index ]; then
 test -s "$2"
 """
            + index
            + """
 for x in amb ann pac 0123 bwt.2bit.64;do echo index > "ref.fa.$x";done
 exit 0
fi
test "$1" = mem
test "$2" = -t
test "$3" = 3
test "$4" = ref.fa
test -s "$5"
"""
            + mem
            + "\ncat <<'EOF'\n"
            + data
            + "EOF\n"
        )
        exe.chmod(0o755)
        dest = self.root / ("report.zip" if report else "out.sam")
        args = [
            "--input",
            str(self.root / "reads.fa"),
            "--format",
            "fasta",
            "--reference",
            str(self.root / "ref.fa"),
            "--threads",
            "3",
            "-o",
            str(dest),
        ]
        if paired:
            args += ["--mate", str(self.root / "mates.fa")]
        if report:
            args += ["--report"]
        a = command_parser("bwa-map").parse_args(args)
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(exe)):
            a.func(a)
        return dest

    def test_bwa_single_name(self):
        (self.root / "reads.fa").write_text(">r/1\nACGT\n")
        sam = HEADER + ONE.replace("r\t", "r/1\t")
        self.assertEqual(
            self.run_map(data=sam, mem="grep -q '^>r/1/1$' reads.bwa").read_text(), sam
        )

    def test_bwa_mates(self):
        (self.root / "reads.fa").write_text(">r.1\nACGT\n")
        (self.root / "mates.fa").write_text(">r.2\nTGCA\n")
        with ZipFile(
            self.run_map(
                paired=True,
                data=HEADER + TWO,
                mem="grep -q '^>r/1$' reads.bwa\ngrep -q '^>r/2$' mate.bwa",
                report=True,
            )
        ) as z:
            self.assertEqual(z.read("alignments.sam").decode(), HEADER + TWO)
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1:],
                [b"1\t1\t0\t1\t0", b"2\t1\t0\t1\t0"],
            )

    def test_bwa_bad_index(self):
        for code in ["exit 1", "exit 0", "touch ref.fa.ann; exit 0"]:
            with self.subTest(code=code), self.assertRaises(SystemExit):
                self.run_map(index=code)
            self.assertFalse((self.root / "out.sam").exists())

    def test_bwa_missing_record(self):
        for data in [HEADER, HEADER + ONE + ONE, HEADER + ONE.replace("4M", "20M")]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.run_map(data=data)
            self.assertFalse((self.root / "out.sam").exists())

    def test_bwa_failed_mem(self):
        with self.assertRaises(SystemExit):
            self.run_map(mem="echo incomplete; exit 2")
        self.assertFalse((self.root / "out.sam").exists())

    def test_bwa_mismatched_names(self):
        (self.root / "mates.fa").write_text(">other\nACGT\n")
        with self.assertRaises(SystemExit):
            self.run_map(paired=True, data=HEADER + TWO)

"""CPC2 CLI, legacy tables and output integrity without an installed backend."""

import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "#ID\ttranscript_length\tpeptide_length\tFickett_score\tpI\tORF_integrity\tORF_Start\tcoding_probability\tlabel\n"
ROW = "record0\t6\t1\t0.3\t5\t1\t2\t0.8\tcoding\n"


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Cpc(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "中文 样例.gz"
        self.src.write_bytes(gzip.compress(">样本 desc\nacguuu\n".encode()))
        self.out = self.root / "result.zip"

    def invoke(self, row=ROW, *, missing=False, fail=False, header=HEADER):
        exe = self.root / "CPC2.py"
        exe.write_text(
            "#!/bin/sh\nset -eu\n"
            + ("exit 1\n" if fail else "")
            + 'test "$PYTHONSAFEPATH" = 1\ntest "$PYTHONPATH" = "$(dirname "$0")"\n'
            + 'grep -qx ACGTTT input.fa\ntest "$5" = -r\ntest "$6" = --ORF\ncat >result.txt <<\'EOF\'\n'
            + header
            + row
            + "EOF\n"
        )
        exe.chmod(0o755)
        args = command_parser("coding-summary").parse_args(
            [
                "--input",
                str(self.src),
                "--predict",
                "--reverse",
                "--orf-start",
                "-o",
                str(self.out),
            ]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            return_value=None if missing else str(exe),
        ):
            args.func(args)

    def test_transcript(self):
        self.invoke()
        with ZipFile(self.out) as z:
            self.assertEqual(
                z.read("classifications.tsv").decode(),
                HEADER + ROW.replace("record0", "样本"),
            )
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1], b"coding\t1\t6\t6\t6"
            )

    def reject(self, **kw):
        with self.subTest(kw=kw), self.assertRaises(SystemExit):
            self.invoke(**kw)
        self.assertFalse(self.out.exists())

    def test_bad_backend(self):
        self.reject(missing=True)
        self.reject(fail=True)
        self.reject(header=HEADER.replace("label", "wrong"))

    def test_records(self):
        for row in [
            "",
            ROW * 2,
            ROW.replace("record0", "record1"),
            ROW.replace("\t6\t", "\t7\t"),
            ROW.replace("coding", "other"),
        ]:
            self.reject(row=row)

    def test_numbers(self):
        for bad in ["NaN", "1.1", "-1", "inf"]:
            self.reject(row=ROW.replace("0.8", bad))
        self.reject(row=ROW.replace("\t2\t", "\t7\t"))

    def test_bad_fasta(self):
        for data in [b">x\nAAA\n>x\nCCC\n", b">x\nA!CG\n", b">x\n"]:
            self.src.write_bytes(gzip.compress(data))
            self.reject()

    def test_replay(self):
        out = self.root / "summary.tsv"
        argv = ["--input", str(self.src), "-o", str(out)]
        cmd = command_parser("coding-summary")
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            for s in [
                HEADER + ROW,
                (HEADER + ROW).replace("ORF_Start\t", "").replace("\t2\t", "\t"),
            ]:
                self.src.write_bytes(gzip.compress(s.encode()))
                args = cmd.parse_args(argv)
                args.func(args)
                self.assertEqual(out.read_text().splitlines()[1], "coding\t1\t6\t6\t6")
                out.unlink()
            for flag in ["--reverse", "--orf-start", "--predict"]:
                with self.assertRaises(SystemExit):
                    args = cmd.parse_args(argv + [flag])
                    args.func(args)

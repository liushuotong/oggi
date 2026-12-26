"""Miniprot dispatch, output validation and regional coordinates."""

import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oggi import command_parser
from oggi.plugins.rust_tables import executable

PAF = "p\t3\t0\t3\t+\ts\t10\t0\t9\t9\t9\t0\n"
GFF = (
    "##gff-version 3\n##PAF\t"
    + PAF
    + "s\tminiprot\tmRNA\t1\t9\t1\t+\t.\tID=t;Target=p 1 3\n"
    "s\tminiprot\tCDS\t1\t9\t1\t+\t0\tParent=t;Target=p 1 3\n"
)
EMPTY = "p\t3\t0\t0\t*\t*\t0\t0\t0\t0\t0\t0\n"


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Miniprot(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="区域 验证 ")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.query = self.dir / "protein.fa.gz"
        self.query.write_bytes(gzip.compress(b">p desc\nAAA\n"))
        self.ref = self.dir / "ref.fa"
        self.ref.write_text(">s\nACGTACGTAC\n")
        self.regions = self.dir / "regions.tsv"
        self.regions.write_text(
            "region\tchrom\tstart\tend\tlength\ns\tchr\t2\t12\t14\n"
        )
        self.full = self.dir / "full.fa"
        self.full.write_text(">x\nAA\n>chr\nNNAC\nGTACGTA\nCNN\n")

    def invoke(
        self,
        text=PAF,
        *,
        gff=False,
        regional=False,
        missing=False,
        fail=False,
        reference=True,
        threads=1,
    ):
        exe = self.dir / "miniprot"
        exe.write_text(
            "#!/bin/sh\nset -eu\n"
            + ("exit 2\n" if fail else "")
            + ("grep -qx ACGTACGTAC target.fa || exit 1\n" if regional else "")
            + "cat <<'END'\n"
            + text
            + "END\n"
        )
        exe.chmod(0o755)
        dest = self.dir / ("out.gff3" if gff or regional else "out.paf")
        argv = ["--input", str(self.query), "--threads", str(threads), "-o", str(dest)]
        if reference:
            argv += ["--reference", str(self.full if regional else self.ref)]
        if regional:
            argv += ["--regions", str(self.regions)]
        if gff:
            argv += ["--gff"]
        args = command_parser("restore-gff" if regional else "paf-summary").parse_args(
            argv
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            return_value=None if missing else str(exe),
        ):
            args.func(args)
        return dest.read_text()

    def test_paf(self):
        self.assertEqual(self.invoke(threads=2), PAF)

    def test_empty_paf(self):
        self.assertEqual(self.invoke(EMPTY), EMPTY)

    def test_gff(self):
        self.assertEqual(self.invoke(GFF, gff=True), GFF)

    def test_region(self):
        text = self.invoke(GFF, regional=True)
        self.assertIn("##sequence-region chr 1 14\n", text)
        self.assertIn("\tchr\t14\t2\t11\t", text)
        self.assertIn("chr\tminiprot\tCDS\t3\t11\t", text)

    def test_unmapped_region(self):
        text = self.invoke("##gff-version 3\n##PAF\t" + EMPTY, regional=True)
        self.assertTrue(text.endswith("##PAF\t" + EMPTY))

    def test_bad_region(self):
        self.full.write_text(">chr\nACGT\n")
        with self.assertRaises(SystemExit):
            self.invoke(GFF, regional=True)

    def test_bad_proteins(self):
        for data in [b">x\nA\n>x\nB\n", b"@bad\n", b">x\n1-A\n", b">empty\n"]:
            self.query.write_bytes(gzip.compress(data))
            with self.assertRaises(SystemExit):
                self.invoke()

    def test_bad_paf(self):
        for data in [
            "",
            PAF + EMPTY,
            EMPTY + EMPTY,
            PAF.replace("\ts\t", "\ty\t"),
            PAF.replace("\t10\t", "\t8\t"),
            PAF.replace("p\t", "q\t"),
        ]:
            with self.assertRaises(SystemExit):
                self.invoke(data)
            self.assertFalse((self.dir / "out.paf").exists())

    def test_bad_gff(self):
        for data in [
            GFF.split("s\tminiprot\tCDS")[0],
            GFF.replace("Parent=t", "Parent=x"),
            GFF.replace("Target=p", "Target=x"),
            GFF.replace("1 3", "1 4"),
            GFF.replace("mRNA\t1", "mRNA\t2"),
        ]:
            with self.assertRaises(SystemExit):
                self.invoke(data, gff=True)
            self.assertFalse((self.dir / "out.gff3").exists())

    def test_options(self):
        for kw in [
            {"threads": 65},
            {"reference": False, "gff": True},
            {"missing": True},
            {"fail": True},
        ]:
            with self.assertRaises(SystemExit):
                self.invoke(**kw)

"""Offline variant contracts with controlled HTS command outputs."""

import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

HEADER = "##fileformat=VCFv4.2\n##source=freeBayes v1.3.10\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tX\n"
ROW = "chr1\t2\t.\tC\tA,CG\t45\t.\t.\tGT\t0/1\n"
SAM = "@HD\tVN:1.6\n@SQ\tSN:chr1\tLN:8\n"
TOOLS = """#!/bin/sh
set -eu
case "$1" in
 faidx) printf 'chr1\\t8\\t6\\t8\\t9\\n' >reference.fa.fai;;
 sort) cat ;;
 quickcheck) test -s reads.bam;;
 view) cat reads.bam;;
 index) echo index >reads.bam.bai;;
 mpileup) echo bcf >pileup.bcf;;
 call) test -s pileup.bcf; cat "$0.test";;
 norm) if [ "$3" = -N ]; then echo checked >&2; else cat; fi;;
esac
"""


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Variants(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="变异 测试 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ref = self.root / "reference.fa.gz"
        self.ref.write_bytes(gzip.compress(b">chr1\nACG\nTACGT\n"))
        self.src = self.root / "reads.sam"
        self.src.write_text(SAM)
        for tool in ["samtools", "bcftools", "freebayes"]:
            exe = self.root / tool
            exe.write_text(
                TOOLS if tool != "freebayes" else '#!/bin/sh\ncat "$0.test"\n'
            )
            exe.chmod(0o755)

    def invoke(
        self,
        data=HEADER + ROW,
        *,
        mode=None,
        report=False,
        missing=False,
        reference=True,
    ):
        for tool in ["freebayes", "bcftools"]:
            (self.root / (tool + ".test")).write_text(data)
        dest = self.root / ("report.zip" if report else "result.vcf")
        src = self.src
        if mode == "normalize":
            src = self.root / "input.vcf"
            src.write_text(data)
        argv = ["--input", str(src), "-o", str(dest)]
        if reference:
            argv += ["--reference", str(self.ref)]
        if mode:
            argv += ["--mode", mode]
        if report:
            argv += ["--report"]
        args = command_parser("vcf-summary" if mode else "freebayes-call").parse_args(
            argv
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            side_effect=lambda k: None if missing else str(self.root / k),
        ):
            args.func(args)
        return dest

    def test_direct(self):
        self.assertEqual(self.invoke().read_text(), HEADER + ROW)

    def test_report(self):
        with ZipFile(self.invoke(report=True)) as z:
            self.assertEqual(z.read("calls.vcf"), (HEADER + ROW).encode())
            self.assertIn(b"chr1\t1\t1\t1\t0\t0", z.read("counts.tsv"))
            self.assertIn(b"checked", z.read("validation.txt"))

    def test_empty(self):
        with ZipFile(self.invoke(HEADER, report=True)) as z:
            self.assertIn(b"chr1\t0\t0\t0\t0\t0", z.read("counts.tsv"))

    def test_bcf_call(self):
        data = (HEADER + ROW).replace("##source=freeBayes v1.3.10\n", "")
        self.assertEqual(self.invoke(data, mode="call").read_text(), data)

    def test_normalize(self):
        self.assertEqual(self.invoke(mode="normalize").read_text(), HEADER + ROW)

    def test_normalized_nonvariant_has_no_alt(self):
        data = HEADER + ROW.replace("A,CG", ".").replace("0/1", "0/0")
        src = self.root / "site.vcf"
        src.write_text(data)
        out = self.root / "counts.tsv"
        args = command_parser("vcf-summary").parse_args(["--input", str(src), "-o", str(out)])
        args.func(args)
        self.assertEqual(out.read_text().splitlines()[1], "chr1\t1\t0\t1\t0\t0\t0\t0")
        with ZipFile(self.invoke(data, mode="normalize", report=True)) as z:
            self.assertEqual(z.read("calls.vcf"), data.encode())
            self.assertIn(b"chr1\t1\t0\t0\t0\t0", z.read("counts.tsv"))
        with self.assertRaises(SystemExit):
            self.invoke(data)
        with self.assertRaises(SystemExit):
            self.invoke(HEADER + ROW.replace("A,CG", "A,."), mode="normalize")

    def test_output_invalid(self):
        for data in [
            HEADER.replace("freeBayes", "unexpected"),
            HEADER + ROW.replace("chr1", "chr2"),
            HEADER + ROW.replace("\t2\t", "\t9\t"),
            HEADER + ROW.replace("45", "nan"),
            HEADER + ROW.rstrip() + "\textra\n",
            "",
        ]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.invoke(data)
            self.assertFalse((self.root / "result.vcf").exists())

    def test_input_invalid(self):
        for text in ["CRAM", "@HD\tVN:1.6\n", SAM.replace("LN:8", "LN:9"), SAM + SAM]:
            self.src.write_text(text)
            with self.assertRaises(SystemExit):
                self.invoke()

    def test_reference_invalid(self):
        for ref in [b">chr1\nACGTA\n", b">chr1\nACGT\n>chr1\nACGT\n", b">chr1\nAXGT\n"]:
            self.ref.write_bytes(gzip.compress(ref))
            with self.assertRaises(SystemExit):
                self.invoke()

    def test_unavailable(self):
        with self.assertRaises(SystemExit):
            self.invoke(missing=True)
        (self.root / "freebayes").write_text("#!/bin/sh\nexit 2\n")
        with self.assertRaises(SystemExit):
            self.invoke()

    def test_missing_reference(self):
        for mode in ["normalize", "call"]:
            with self.assertRaises(SystemExit):
                self.invoke(mode=mode, reference=False)

    def test_reference_mismatch_diagnostic(self):
        (self.root / "bcftools").write_text(
            "#!/bin/sh\necho '[E::norm] mismatch' >&2\n"
        )
        with self.assertRaises(SystemExit):
            self.invoke()

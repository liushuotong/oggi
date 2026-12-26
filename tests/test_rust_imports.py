"""The external programs here are controlled test doubles, never remote clients."""

import gzip
import os
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import IMPORTS
from oggi.plugins.rust_tables import executable

CASES = {
    "motif-crosswalk": "--input pairs85.tsv --catalog test.meme -o joined.zip",
    "restore-sam": "--input local.sam --regions regions.tsv -o restored.sam",
    "restore-gff": "--input local.gff --regions regions.tsv -o restored.gff3",
    "ranbow-eval": "--input result.sing -o eval.zip",
    "gfa-view": "--input graph.gfa -o graph.zip",
    "trim-polya": "--input reads.fq -o clean.fq",
    "family-members": "--input families.tsv -o families.zip",
    "plant-landmarks": "--input plant.fa --ends -o plant.zip",
    "relative-expression": "--input relative.tsv --reference A -o relative.zip",
    "abif-quality": "--input demo.ab1 -o qc.zip",
    "ena-transfer": "--input paths.tsv -o plan.zip",
    "collinearity-table": "--input blocks.txt -o blocks.tsv",
    "coords-summary": "--input spans.txt -o spans.tsv",
    "lens-compare": "--input a.lens --other b.lens -o lengths.tsv",
    "coding-summary": "--input cpc.txt -o classes.tsv",
    "delta-view": "--input values.tsv -o delta.svg",
}
FILES = {
    "pairs85.tsv": "source\ttarget\nA\tX\nA\tY\nB\tY\nunknown\tZ\n",
    "test.meme": "MEME version 4\n\nALPHABET= ACGT\n\n"
    + "".join(
        f"MOTIF {i} {name}\nletter-probability matrix: alength= 4 w= 1\n0.25 0.25 0.25 0.25\n\n"
        for i, name in enumerate("AABC", 1)
    ),
    "regions.tsv": "region\tchrom\tstart\tend\tlength\na\tchr1\t100\t150\t600\nb\tchr1\t400\t450\t600\nc\tchr2\t0\t50\t90\n",
    "local.sam": "@HD\tVN:1.6\tSO:coordinate\n@SQ\tSN:a\tLN:50\n@SQ\tSN:b\tLN:50\nr\t99\ta\t1\t60\t2M6N2M\t=\t47\t50\tAAAA\t!!!!\tSA:Z:b,1,-,4M,10,1;\nr\t147\ta\t47\t60\t4M\t=\t1\t-50\tTTTT\t!!!!\n",
    "local.gff": "##gff-version 3\n##sequence-region a 1 50\n##PAF\tq\t10\t0\t10\t-\ta\t50\t0\t50\t10\t50\t60\n"
    + "a\tminiprot\tmRNA\t1\t50\t.\t-\t.\tID=x;Target=q 1 10\n"
    + "a\tminiprot\tCDS\t10\t12\t.\t-\t1\tParent=x\n",
    "result.sing": "8\t1\n3\t0\n",
    "graph.gfa": "H\tVN:Z:1.0\nL\ta\t+\tb\t-\t2M\nS\ta\tACTG\nS\tb\t*\tLN:i:6\nS\tc\t*\nL\tb\t+\tb\t+\t*\n",
    "reads.fq": "@甲 note\nTTTC\nGAAA\n+甲\n1234\n5678\n@b\nCGAA\n+\n1234\n@c\nAAAA\n+\n5678\n",
    "families.tsv": "id\tentry\ttype\tname\na\tIPR000001\tfamily\tOne\na\tIPR000001\tfamily\tOne\nb\tIPR000001\tfamily\tOne\nb\tIPR000002\tfamily\tTwo\nc\tIPR000003\tdomain\tThree\n",
    "plant.fa": ">chrA\n" + "CCCTAAA" * 8 + "N" * 50 + "TTTAGGG" * 6 + "\n",
    "relative.tsv": "sample\tgroup\tmetric\tdelta_ct\ns1\tA\tx\t3\ns2\tA\tx\t5\ns3\tB\tx\t1\ns4\tB\tx\t3\ns2\tA\ty\t-2\ns4\tB\ty\t0\n",
    "matrix.tsv": "id\tlength_bp\tB\tA\ng2\t2000\t20\t0\ng1\t1000\t10\t5\n",
    "paths.tsv": "run\tfastq_aspera\nexample\tfasp.sra.ebi.ac.uk:vol1/fastq/example/A.fastq.gz;vol1/fastq/example/B.fastq.gz\n",
    "header.sra": "NCBI.sraSYNTHETIC-HEADER-ONLY",
    "blocks.txt": "## Alignment 0: score=123 e_value=0 N=2 c1&c2 plus\n 0- 0:\tA\tB\t0\n 0- 1:\tC\tD\t0\n",
    "spans.txt": "1\t10\t10\t1\t10\t10\t90\tX\tY\n",
    "a.lens": "c\t100\t5\nd\t20\t0\n",
    "b.lens": "c\t90\t8\n",
    "scores.txt": "# table\nA - X - 0.01 20 0 0.01 20 0 1 1 1 1 1 1 1 1 test\n",
    "cpc.txt": "#ID\tlength\na\t120\t1\t4\t2\t1\t0.2\tother\nb\t140\t1\t4\t2\t1\t0.1\tother\n",
    "values.tsv": "chrom\tposition\tdelta\nc\t10\t-0.4\nc\t12\t0.2\nd\t6\t0.8\n",
}


def abif(scores, revision=2):
    def entry(name, kind, size, count, offset):
        return struct.pack(
            ">4sIHHIIII", name, revision, kind, size, count, size * count, offset, 0
        )

    result = b"ABIF" + struct.pack(">H", 101) + entry(b"tdir", 1023, 28, 2, 128)
    payload = b""
    result = result.ljust(128, b"\0")
    for key, data in [(b"PBAS", b"N" * len(scores)), (b"PCON", bytes(scores))]:
        if len(data) <= 4:
            offset = int.from_bytes(data.ljust(4, b"\0"), "big")
        else:
            offset = 184 + len(payload)
            payload += data
        result += entry(key, 2, 1, len(data), offset)
    return result + payload


def trace_fixture(peaks=(1, 3, 5), lengths=(7, 7, 7, 7), revision=2, original=None):
    fields = [
        (b"PBAS", revision, 2, 1, b"N" * 3),
        (b"PCON", revision, 2, 1, bytes([20, 30, 40])),
        (b"PLOC", revision, 4, 2, struct.pack(">3h", *peaks)),
    ]
    if original is not None:
        positions, quality = original
        fields.extend(
            [
                (b"PBAS", 1, 2, 1, b"N" * len(quality)),
                (b"PCON", 1, 2, 1, bytes(quality)),
                (b"PLOC", 1, 4, 2, struct.pack(f">{len(positions)}h", *positions)),
            ]
        )
    for i, n in enumerate(lengths):
        fields.append(
            (
                b"DATA",
                i + 9,
                4,
                2,
                struct.pack(">" + str(n) + "h", *(j - i for j in range(n))),
            )
        )

    def tag(key, k, t, size, n, offset):
        return struct.pack(">4sIHHIIII", key, k, t, size, n, n * size, offset, 0)

    head = (
        b"ABIF" + struct.pack(">H", 101) + tag(b"tdir", 1, 1023, 28, len(fields), 128)
    ).ljust(128, b"\0")
    payload = b""
    for key, k, t, size, value in fields:
        if len(value) <= 4:
            offset = int.from_bytes(value.ljust(4, b"\0"), "big")
        else:
            offset = 128 + 28 * len(fields) + len(payload)
            payload += value
        head += tag(key, k, t, size, len(value) // size, offset)
    return head + payload


def fixtures(root):
    (root / "demo.ab1").write_bytes(abif([10, 20, 30, 40, 25, 31]))
    for k, v in FILES.items():
        (root / k).write_text(v)


@unittest.skipUnless(executable(), "build oggi-tables first")
class Imports(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="导入 11 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def scan(self, script, *, plot=False, hits=None, bed=None):
        src = self.root / "hits.tsv"
        src.write_text(
            hits
            if hits is not None
            else "a\tb\t95\t10\t0\t0\t1\t10\t1\t10\t1e-10\t45\n"
        )
        pos = self.root / "positions.bed"
        pos.write_text(bed if bed is not None else "aa\t0\t10\ta\nbb\t10\t20\tb\n")
        backend = self.root / "mock MCScanX"
        backend.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
        backend.chmod(0o700)
        name = "genome-dotplot" if plot else "collinearity-table"
        out = self.root / ("plot.svg" if plot else "report.zip")
        args = command_parser(name).parse_args(
            ["--input", str(src), "--positions", str(pos), "-o", str(out)]
            + (["--mcscanx"] if plot else [])
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(backend)
        ):
            args.func(args)
        return out

    report = "printf '## Alignment 0: N=1 aa&bb plus\\n 0- 0:\\ta\\tb\\t1e-10\\n' >job.collinearity"
    no_blocks = (
        "echo '# Number of collinear genes: 0, Percentage: 0.00' > job.collinearity"
    )

    def test_mcscan_package(self):
        with ZipFile(self.scan(self.report)) as z:
            self.assertIn(b"0\taa&bb\tplus\t1", z.read("blocks.tsv"))
            self.assertEqual(b"aa\ta\t1\t10\nbb\tb\t11\t20\n", z.read("positions.tsv"))
            self.assertIn(b"1 blocks", z.read("dotplot.html"))

    def test_mcscan_direct(self):
        svg = ET.parse(self.scan(self.report, plot=True))
        self.assertEqual(len(svg.findall(".//{*}circle")), 1)

    def test_mcscan_empty(self):
        with ZipFile(self.scan(self.no_blocks)) as z:
            self.assertNotIn("dotplot.html", z.namelist())
            self.assertEqual(len(z.read("blocks.tsv").splitlines()), 1)
        with self.assertRaisesRegex(SystemExit, "no blocks"):
            self.scan(self.no_blocks, plot=True)

    def test_mcscan_reject_positions(self):
        for bed in [
            "aa\t0\t10\ta\naa\t10\t20\ta\n",
            "aa\t0\t0\ta\n",
            "aa\t0\t2147483648\ta\n",
            "a&b\t0\t2\ta\n",
        ]:
            with (
                self.subTest(bed=bed),
                self.assertRaisesRegex(SystemExit, "Invalid position|number too large"),
            ):
                self.scan(self.report, bed=bed)

    def test_mcscan_reject_hits(self):
        for hit in [
            "a\tb",
            "a\tz\t90\t3\t0\t0\t1\t3\t1\t3\t1\t4",
            "a\tb\t101\t3\t0\t0\t1\t3\t1\t3\t1\t4",
            "a\ta\t90\t3\t0\t0\t1\t3\t1\t3\t1\t4",
        ]:
            with (
                self.subTest(hit=hit),
                self.assertRaisesRegex(SystemExit, "Invalid twelve|No non-self"),
            ):
                self.scan(self.report, hits=hit)

    def test_mcscan_bad_backend(self):
        for script in [
            "exit 1",
            "true",
            ": >job.collinearity",
            self.report.replace("N=1", "N=2"),
            self.report.replace("aa&bb", "bb&aa"),
        ]:
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.scan(script)

    def diamond_run(
        self, script, *, data=">q one\nMKP*\n>z\nWYF\n", reference=False, block=False
    ):
        src = self.root / "input.faa"
        src.write_text(data)
        backend = self.root / "mock diamond"
        backend.write_text(
            '#!/bin/sh\nset -eu\nif [ "$1" = makedb ]; then exit 0; fi\n'
            + script
            + "\n"
        )
        backend.chmod(0o700)
        opts = []
        if reference:
            ref = self.root / "target.fa"
            ref.write_text(">r\nWYP\n")
            opts = ["--reference", str(ref)]
        if block:
            bed = self.root / "pos.bed"
            bed.write_text("aa\t0\t3\tq\nbb\t0\t3\tz\n")
            opts = ["--positions", str(bed)]
        out = self.root / "result.zip"
        args = command_parser(
            "collinearity-table" if block else "tabular-hits"
        ).parse_args(["--diamond", "--input", str(src), *opts, "-o", str(out)])
        with patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=str(backend)
        ):
            args.func(args)
        with ZipFile(out) as z:
            return {k: z.read(k) for k in z.namelist()}

    hit = "q\tz\t99\t3\t0\t0\t1\t3\t1\t3\t0.01\t12"

    def test_diamond_self(self):
        files = self.diamond_run(f"grep -qx MKP query.fa\necho '{self.hit}' > hits.tsv")
        self.assertIn(b"q\t1\t1\t12\nz\t0\t0\tNA", files["summary.tsv"])
        self.assertIn(b"makedb --in query.fa", files["diamond.log"])

    def test_diamond_reference(self):
        row = self.hit.replace("\tz\t", "\tr\t")
        files = self.diamond_run(
            f"grep -qx WYP reference.fa\necho '{row}' > hits.tsv", reference=True
        )
        self.assertEqual(files["hits.tsv"], (row + "\n").encode())

    def test_diamond_no_hits(self):
        files = self.diamond_run(": >hits.tsv")
        self.assertEqual(files["summary.tsv"].count(b"\t0\t0\tNA"), 2)

    def test_diamond_empty_blocks(self):
        script = (
            'if [ "$1" = blastp ]; then : >hits.tsv; else test ! -s job.blast; '
            + self.no_blocks
            + "; fi"
        )
        files = self.diamond_run(script, block=True)
        self.assertEqual(files["hits.tsv"], b"")
        self.assertNotIn("dotplot.html", files)

    def test_diamond_invalid_input(self):
        for data in [">q\nAA-A", ">q\nA\n>q\nM", ">q\n*", ">x\nMPP"]:
            with (
                self.subTest(data=data),
                self.assertRaisesRegex(SystemExit, "protein|Duplicate"),
            ):
                self.diamond_run("exit 2", data=data, block=True)

    def test_diamond_invalid_output(self):
        for row in [
            self.hit.replace("q", "x"),
            self.hit.replace("99", "101"),
            self.hit.replace("1\t3", "1\t5"),
            self.hit.replace("0.01", "NaN"),
            "bad",
        ]:
            with self.subTest(row=row), self.assertRaises(SystemExit):
                self.diamond_run(f"echo '{row}' >hits.tsv")

    def test_diamond_failure(self):
        for script in ["exit 2", "true"]:
            with self.subTest(script=script), self.assertRaises(SystemExit):
                self.diamond_run(script)
            self.assertFalse((self.root / "result.zip").exists())

    def call(self, key, opts=None):
        args = command_parser(key).parse_args(CASES[key].split() + (opts or []))
        for attr in ("input", "output", "other", "regions", "catalog"):
            if getattr(args, attr, None):
                setattr(args, attr, str(self.root / getattr(args, attr)))
        args.func(args)
        return Path(args.output)

    def test_crosswalk(self):
        with ZipFile(self.call("motif-crosswalk")) as z:
            self.assertEqual(
                z.read("selected.meme").decode(), FILES["test.meme"].split("MOTIF 4")[0]
            )
            self.assertEqual(z.read("unmatched.tsv"), b"source\ttarget\nunknown\tZ\n")
            self.assertEqual(z.read("unused.tsv"), b"motif\talternate\n4\tC\n")
            self.assertEqual(
                z.read("annotations.tsv").decode().splitlines()[1:],
                [
                    "A\tX\t1\tA\t2\t2\t1",
                    "A\tX\t2\tA\t2\t2\t1",
                    "A\tY\t1\tA\t2\t2\t2",
                    "A\tY\t2\tA\t2\t2\t2",
                    "B\tY\t3\tB\t1\t1\t2",
                ],
            )

    def test_crosswalk_revisions(self):
        (self.root / "old.tsv").write_text("target\tsource\nX\tA\nY\tC\nY\tA\n旧\tB\n")
        with ZipFile(self.call("motif-crosswalk")) as z:
            baseline = {k: z.read(k) for k in z.namelist()}
        with ZipFile(
            self.call("motif-crosswalk", ["--other", "old.tsv", "-o", "both.zip"])
        ) as z:
            for k, original in baseline.items():
                self.assertEqual(z.read(k), original)
            self.assertEqual(
                z.read("pair-changes.tsv").decode().splitlines()[1:],
                [
                    "A\tX\tretained\t2",
                    "A\tY\tretained\t2",
                    "B\tY\tadded\t1",
                    "B\t旧\tremoved\t1",
                    "C\tY\tremoved\t1",
                    "unknown\tZ\tadded\t0",
                ],
            )
            self.assertEqual(
                z.read("target-changes.tsv").decode().splitlines()[1:],
                [
                    "X\tunchanged\t1\t1\t1\t0\t0\t2\t2\t0\t1",
                    "Y\tchanged\t2\t2\t1\t1\t1\t3\t3\t0\t1",
                    "Z\tadded\t0\t1\t0\t1\t0\t0\t0\t1\t0",
                    "旧\tremoved\t1\t0\t0\t0\t1\t1\t0\t0\t0",
                ],
            )

    def test_crosswalk_revision_compressed_primary(self):
        (self.root / "old.gz").write_bytes(gzip.compress(b"source\ttarget\n4\tX\n"))
        with ZipFile(
            self.call("motif-crosswalk", ["--key", "motif", "--other", "old.gz"])
        ) as z:
            self.assertNotIn("selected.meme", z.namelist())
            self.assertIn(b"4\tX\tremoved\t1\n", z.read("pair-changes.tsv"))
            self.assertIn(
                b"X\tchanged\t1\t1\t0\t1\t1\t1\t0\t1\t0", z.read("target-changes.tsv")
            )

    def test_crosswalk_revision_identical(self):
        with ZipFile(self.call("motif-crosswalk", ["--other", "pairs85.tsv"])) as z:
            self.assertEqual(z.read("target-changes.tsv").count(b"\tunchanged\t"), 3)
            self.assertEqual(z.read("pair-changes.tsv").count(b"\tretained\t"), 4)

    def test_crosswalk_bad_previous(self):
        for data in ("A\tX\nA\tX\n", "A B\tY\n", "A\t\n", "", "A\x00B\tX\n"):
            (self.root / "old.tsv").write_text("source\ttarget\n" + data)
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.call("motif-crosswalk", ["--other", "old.tsv"])
            self.assertFalse((self.root / "joined.zip").exists())

    def test_crosswalk_primary(self):
        data = FILES["test.meme"].replace("\n", "\r\n").replace("4 C", "4")
        (self.root / "test.gz").write_bytes(gzip.compress(data.encode()))
        (self.root / "pairs85.tsv").write_text("target\tsource\n测试\t4\n")
        with ZipFile(
            self.call("motif-crosswalk", ["--catalog", "test.gz", "--key", "motif"])
        ) as z:
            self.assertIn("4\t测试\t4\t\t1\t1\t1", z.read("annotations.tsv").decode())
            self.assertEqual(
                z.read("selected.meme").decode(),
                data.split("MOTIF")[0] + "MOTIF" + data.split("MOTIF")[-1],
            )

    def test_crosswalk_none(self):
        with ZipFile(self.call("motif-crosswalk", ["--key", "motif"])) as z:
            self.assertNotIn("selected.meme", z.namelist())
            self.assertEqual(z.read("unmatched.tsv").decode(), FILES["pairs85.tsv"])

    def test_crosswalk_invalid(self):
        for a, b in [
            ("4 C", "3 C"),
            ("0.25", "NaN"),
            ("0.25", "0.5"),
            ("w= 1", "w= 2"),
            ("alength= 4", "alength= 5"),
            ("MEME", "INVALID"),
        ]:
            (self.root / "test.meme").write_text(FILES["test.meme"].replace(a, b, 1))
            with self.subTest(a=a, b=b), self.assertRaises(SystemExit):
                self.call("motif-crosswalk")
            self.assertFalse((self.root / "joined.zip").exists())

    def test_crosswalk_duplicate(self):
        (self.root / "pairs85.tsv").write_text(FILES["pairs85.tsv"] + "A\tY\n")
        with self.assertRaises(SystemExit):
            self.call("motif-crosswalk")
        self.assertFalse((self.root / "joined.zip").exists())

    def test_polya_both_and_zip(self):
        with ZipFile(
            self.call("trim-polya", ["--end", "both", "-o", "report.zip"])
        ) as z:
            self.assertEqual(
                z.read("trimmed.fastq").decode(),
                "@甲 note\nCG\n+\n45\n@b\nCGAA\n+\n1234\n",
            )
            self.assertIn(b"3\t2\t1\t2\t3\t7", z.read("summary.tsv"))
            self.assertIn(b"3\tc\t4\t0\t4\t0\tfalse", z.read("reads.tsv"))

    def test_polya_gzip(self):
        with gzip.open(self.root / "reads.fq.gz", "wt") as f:
            f.write(FILES["reads.fq"])
        out = self.call("trim-polya", ["--input", "reads.fq.gz", "-o", "out.fastq.gz"])
        with gzip.open(out, "rt") as f:
            self.assertEqual(f.read(), "@甲 note\nTTTCG\n+\n12345\n@b\nCGAA\n+\n1234\n")

    def test_polya_fasta_scoring(self):
        (self.root / "x.fa").write_text(">x desc\nCCAA\nACAa\n>y\nGGAA\n>z\nGGAAcAAA\n")
        file = self.call("trim-polya", ["--input", "x.fa", "-o", "clean.fa"])
        self.assertEqual(file.read_text(), ">x desc\nCC\n>y\nGGAA\n>z\nGGAAc\n")
        exact = self.call(
            "trim-polya", ["--input", "x.fa", "--exact", "-o", "exact.fa"]
        )
        self.assertEqual(exact.read_text(), ">x desc\nCCAAACAa\n>y\nGGAA\n>z\nGGAAc\n")

    def test_polya_filter(self):
        out = self.call("trim-polya", ["--end", "head-t", "--min-keep", "5"])
        self.assertEqual(out.read_text(), "@甲 note\nCGAAA\n+\n45678\n")
        with self.assertRaises(SystemExit):
            self.call("trim-polya", ["--min-keep", "100", "-o", "none.fq"])
        self.assertFalse((self.root / "none.fq").exists())
        with ZipFile(
            self.call("trim-polya", ["--min-keep", "100", "-o", "none.zip"])
        ) as z:
            self.assertEqual(z.read("trimmed.fastq"), b"")

    def test_polya_corrupt(self):
        for bad in (
            "@x\nATT\n+\n!!\n",
            "@x\nATX\n+\n!!!\n",
            "@x\nTTC\n+y\n!!!\n",
            "@x\nAAA\n+\n!!!!\n",
        ):
            (self.root / "reads.fq").write_text(FILES["reads.fq"] + bad)
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.call("trim-polya")
            self.assertFalse((self.root / "clean.fq").exists())

    def test_polya_options(self):
        for args in (
            ["--min-keep", "0"],
            ["--min-tail", "-1"],
            ["-o", "mixed.fa"],
            ["-o", "mixed.fa.gz"],
            ["-o", "file.zip.gz"],
        ):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                self.call("trim-polya", args)

    def qtl(self, rows, mode="qtlseq", *args):
        (self.root / "values.tsv").write_text(
            "CHROM\tPOS\ttricubeDeltaSNP\tCI_99\tGprime\tpvalue\tqvalue\n" + rows
        )
        return self.call("delta-view", ["--mode", mode, "-o", "report.zip", *args])

    def test_qtl_intervals_and_sorting(self):
        with ZipFile(
            self.qtl(
                "A&B\t3\t-0.4\t0.2\t3\t0.1\t0.1\nA&B\t1\t0.5\t0.2\t1\t0.1\t0.1\nA&B\t2\t0.2\t0.2\t4\t0.2\t0.1\n"
            )
        ) as z:
            self.assertEqual(
                z.read("regions.tsv").decode().splitlines()[1:],
                [
                    "A&B\t1\t1\t1\t0\t1\tInf\t0.5\t1\t0.5",
                    "A&B\t2\t3\t3\t0\t1\tInf\t-0.4\t3\t-0.4",
                ],
            )
            self.assertEqual(
                len(ET.fromstring(z.read("plot.svg")).findall(".//{*}circle")), 3
            )

    def test_qtl_multiple_chromosomes(self):
        with ZipFile(
            self.qtl("B\t1\t0.4\t0.2\t1\t0.1\t0.1\nA\t1\t0.4\t0.2\t1\t0.1\t0.1\n")
        ) as z:
            rows = z.read("regions.tsv").splitlines()[1:]
            self.assertEqual(
                [r.split(b"\t")[:2] for r in rows], [[b"A", b"1"], [b"B", b"2"]]
            )

    def test_qtl_gprime_cutoff(self):
        with ZipFile(
            self.qtl(
                "A\t1\t0.1\t0.2\t5\t0.001\t0.05\nA\t5\t0.3\t0.2\t3\t0.02\t0.04\nA\t7\t0\t0.2\t1\t0.9\t0.9\n",
                "gprime",
            )
        ) as z:
            self.assertIn(b"\t0.02\t3", z.read("settings.tsv"))
            row = z.read("regions.tsv").decode().splitlines()[1].split("\t")
            self.assertEqual(row[2:6], ["1", "5", "4", "2"])
            self.assertAlmostEqual(float(row[13]), 2**0.5)
            self.assertEqual(float(row[14]), 4)

    def test_qtl_no_hits(self):
        with ZipFile(self.qtl("A\t1\t0.1\t0.2\t3\t0.05\t0.06\n", "gprime")) as z:
            self.assertEqual(len(z.read("regions.tsv").splitlines()), 1)
            self.assertIn(b"\tNA\tNA", z.read("settings.tsv"))
            ET.fromstring(z.read("plot.svg"))

    def test_qtl_ambiguous_cutoff(self):
        with ZipFile(
            self.qtl(
                "A\t1\t0.2\t0.3\t3\t0.001\t0.01\nA\t2\t0.1\t0.2\t2\t0.001\t0.01\n",
                "gprime",
            )
        ) as z:
            self.assertIn(b"\t0.001\tNA", z.read("settings.tsv"))
            self.assertEqual(
                z.read("regions.tsv").splitlines()[1].split(b"\t")[14], b"NA"
            )

    def test_qtl_bad_records(self):
        row = "A\t1\t0.3\t0.2\t4\t0.1\t0.1\n"
        for data in (
            row + row,
            row.replace("0.1", "nan"),
            row.replace("0.3", "1.2"),
            row.replace("0.1", "-1"),
            row.replace("\t1\t", "\t0\t"),
        ):
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.qtl(data, "gprime")
            self.assertFalse((self.root / "report.zip").exists())

    def test_qtl_bad_options(self):
        for options in (
            ["--alpha", "0.2"],
            ["--mode", "gprime", "--interval", "95"],
            ["--mode", "qtlseq"],
            ["--mode", "gprime", "--alpha", "0", "-o", "out.zip"],
        ):
            with self.subTest(options=options), self.assertRaises(SystemExit):
                self.call("delta-view", options)

    def wgdi(self, row, *opts):
        src = self.root / "data.csv"
        src.write_text("chr1,chr2,length,pvalue,block1,block2,ks\n" + row + "\n")
        return self.call(
            "lens-compare", ["--blocks", str(src), "-o", "plot.zip", *opts]
        )

    def test_wgdi_order_and_duplicates(self):
        (self.root / "a.lens").write_text("z&x\t20\t5\nc\t100\t5\n")
        path = self.wgdi("c,c,4,0.001,1_2_3_1,8_4_3_8,_0_3_-1_0\nz&x,c,1,0.01,5,1,2")
        with ZipFile(path) as z:
            self.assertEqual(
                z.read("points.tsv").decode().splitlines()[1:],
                ["1\tc\t1\tc\t8\t0.0\t1.0\t0.6", "1\tc\t2\tc\t4\t3.0\t0.5\t0.7"],
            )
            self.assertIn(b"1\t4\t0.001\tfalse\t1\t1\t2", z.read("blocks.tsv"))
            self.assertIn(b"z&x", z.read("lengths.tsv"))
            self.assertEqual(
                len(ET.fromstring(z.read("ks.svg")).findall(".//{*}circle")), 2
            )

    def test_wgdi_dotplot_handoff(self):
        path = self.wgdi("c,c,2,0,1_4,2_6,1_0.5")
        out = self.root / "dots.svg"
        args = command_parser("genome-dotplot").parse_args(
            ["--input", str(path), "--label-col", "ks", "-o", str(out)]
        )
        args.func(args)
        self.assertEqual(len(ET.parse(out).findall(".//{*}circle")), 2)
        out.unlink()
        with ZipFile(path, "w") as z:
            z.writestr("../points.tsv", "x\ty\n1\t2\n")
        with self.assertRaises(SystemExit):
            args.func(args)
        self.assertFalse(out.exists())

    def test_wgdi_filters(self):
        with ZipFile(
            self.wgdi(
                "c,c,2,0.05,5_2,1_2,2_2.1\nc,c,1,0.01,2,1,1",
                "--min-pairs",
                "2",
                "--max-p",
                "0.1",
                "--max-ks",
                "2",
            )
        ) as z:
            self.assertEqual(len(z.read("points.tsv").splitlines()), 2)

    def test_wgdi_invalid_blocks(self):
        for row in (
            "c,c,1,0,1,1,NaN",
            "c,c,2,0,1,1,1",
            "c,c,1,0,6,1,1",
            "d,c,1,0,1,1,1",
            "c,X,1,0,1,1,1",
            "c,c,1,0,1,0,1",
            "c,c,1,1,1,1,1",
            "c,c,1,0,1,1,-1",
        ):
            with self.subTest(row=row), self.assertRaises(SystemExit):
                self.wgdi(row)
            self.assertFalse((self.root / "plot.zip").exists())

    def test_wgdi_require_blocks(self):
        for args in (["-o", "out.zip"], ["--max-ks", "1"]):
            with self.assertRaises(SystemExit):
                self.call("lens-compare", args)

    def test_restore_sam(self):
        lines = self.call("restore-sam").read_text().splitlines()
        self.assertEqual(
            lines[:3],
            ["@HD\tVN:1.6\tSO:unsorted", "@SQ\tSN:chr1\tLN:600", "@SQ\tSN:chr2\tLN:90"],
        )
        self.assertIn("chr1\t101\t60\t2M6N2M\t=\t147\t50", lines[3])
        self.assertIn("SA:Z:chr1,401,-,4M,10,1;", lines[3])
        self.assertIn("chr1\t147\t60\t4M\t=\t101\t-50", lines[4])

    def test_restore_mates(self):
        (self.root / "local.sam").write_text(
            "r\t99\ta\t5\t20\t1M\tb\t3\t99\tA\t!\ns\t97\ta\t6\t20\t1M\tc\t2\t0\tA\t!\nu\t4\t*\t0\t0\t*\t*\t0\t0\t*\t*\n"
        )
        s = self.call("restore-sam").read_text()
        self.assertIn("r\t97\tchr1\t105\t20\t1M\t=\t403\t0", s)
        self.assertIn("s\t97\tchr1\t106\t20\t1M\tchr2\t2\t0", s)
        self.assertIn("u\t4\t*\t0\t0\t*\t*\t0\t0", s)

    def test_restore_gff(self):
        s = self.call("restore-gff").read_text()
        self.assertIn("##sequence-region chr1 1 600", s)
        self.assertIn("##PAF\tq\t10\t0\t10\t-\tchr1\t600\t100\t150", s)
        self.assertIn("mRNA\t101\t150\t.\t-\t.\tID=x;Target=q 1 10", s)
        self.assertIn("CDS\t110\t112\t.\t-\t1\tParent=x", s)

    def test_restore_gzip(self):
        data = "c\tminiprot\tCDS\t50\t50\t.\t+\t0\tParent=x\n"
        (self.root / "g.gz").write_bytes(gzip.compress(data.encode()))
        self.assertIn(
            "chr2\tminiprot\tCDS\t50\t50",
            self.call("restore-gff", ["--input", "g.gz"]).read_text(),
        )

    def test_restore_invalid_map(self):
        for extra in [
            "a\tchr3\t1\t2\t3",
            "d\tchr1\t0\t1\t100",
            "d\tchr3\t3\t3\t5",
            "d\tchr3\t0\t6\t5",
        ]:
            (self.root / "regions.tsv").write_text(FILES["regions.tsv"] + extra + "\n")
            with self.subTest(extra=extra), self.assertRaises(SystemExit):
                self.call("restore-gff")
            self.assertFalse((self.root / "restored.gff3").exists())

    def test_restore_invalid_sam(self):
        for old, new in [
            ("LN:50", "LN:49"),
            ("2M6N2M", "2M48N2M"),
            ("2M6N2M", "4M1"),
            ("SA:Z:b", "SA:Z:no"),
            ("SA:Z:b", "XA:Z:b"),
            ("SA:Z:b,1", "SA:Z:b,49"),
            ("=\t47", "=\t51"),
            ("2M6N2M", "2M\t"),
        ]:
            (self.root / "local.sam").write_text(FILES["local.sam"].replace(old, new))
            with self.subTest(new=new), self.assertRaises(SystemExit):
                self.call("restore-sam")
            self.assertFalse((self.root / "restored.sam").exists())

    def test_restore_invalid_gff(self):
        for old, new in [
            ("a 1 50", "a 1 51"),
            ("a\t50\t0", "b\t49\t0"),
            ("CDS\t10", "CDS\t0"),
            ("CDS\t10", "CDS\t13"),
            ("Parent=x", "Parent=x\n##FASTA"),
            ("a\tminiprot", "unknown\tminiprot"),
        ]:
            (self.root / "local.gff").write_text(FILES["local.gff"].replace(old, new))
            with self.subTest(new=new), self.assertRaises(SystemExit):
                self.call("restore-gff")
            self.assertFalse((self.root / "restored.gff3").exists())

    def compare_ranbow(self, a, b, *flags):
        for name, data in [("first", a), ("second", b)]:
            with ZipFile(self.root / (name + ".zip"), "w") as z:
                for i, raw in enumerate(data):
                    z.writestr(f"{i}/ranbow.single.eval", raw)
        return self.call(
            "ranbow-eval", ["--input", "first.zip", "--other", "second.zip", *flags]
        )

    def test_ranbow_compare_ids(self):
        def record(i, label="x", n=1):
            return "".join(
                f"{t}\t{i}\t{label}\t{n}\t0\t{n}\n" for t in (">>>>", "++++")
            )

        a = record("a") + record("b") + record("c") + record("d")
        b = record("d") + record("c", "x", 3) + record("b", "y") + record("e")
        with ZipFile(self.compare_ranbow([a], [b])) as z:
            changes = z.read("changes.tsv").decode()
            self.assertIn("d\tsame\t4\t1", changes)
            self.assertIn("b\tlabel_changed", changes)
            self.assertIn("c\tmetrics_changed", changes)
            self.assertIn("a\tfirst_only", changes)
            self.assertIn("e\tsecond_only", changes)
            self.assertIn(b"matches\t4\t6\t2", z.read("comparison.tsv"))

    def test_ranbow_processors(self):
        a = ">>>>\tr\tx\t1\t0\t1\n++++\tr\tx\t1\t0\t1\n"
        with self.assertRaises(SystemExit):
            self.compare_ranbow([a, a], [a])
        with ZipFile(self.compare_ranbow([a, a], [a], "--by-shard")) as z:
            self.assertIn(b"1\tr\tfirst_only", z.read("changes.tsv"))
        with self.assertRaises(SystemExit):
            self.compare_ranbow([a + a], [a], "--by-shard")

    def test_ranbow_compare_tie(self):
        a = ">>>>\tr\tx\t1\t0\t1\n++++\tr\tx\t1\t0\t1\n"
        b = ">>>>\tr\tx\t1\t0\t1\n>>>>\tr\ty\t2\t1\t1\n++++\tr\tx\t1\t0\t1\n"
        with ZipFile(self.compare_ranbow([a], [b])) as z:
            self.assertIn(b"metrics_changed", z.read("changes.tsv"))
            self.assertTrue(z.read("changes.tsv").rstrip().endswith(b"1\t2"))

    def test_ranbow_summary_only(self):
        a = ">>>>\tprivate-id\tx\t1\t0\t1\n++++\tprivate-id\tx\t1\t0\t1\n"
        with ZipFile(self.compare_ranbow([a + a], [a], "--summary-only")) as z:
            self.assertNotIn("changes.tsv", z.namelist())
            self.assertFalse(any(b"private-id" in z.read(f) for f in z.namelist()))
            self.assertIn(b"records\t2\t1\t-1", z.read("comparison.tsv"))

    def test_ranbow_compare_counts(self):
        with ZipFile(self.compare_ranbow(["0 0\n"], ["3 1\n"])) as z:
            self.assertNotIn("states.tsv", z.namelist())
            self.assertIn(b"match_fraction\t\t0.75\t\n", z.read("comparison.tsv"))
        with self.assertRaises(SystemExit):
            self.compare_ranbow(["1 1"], ["0 0"], "--by-shard")

    def test_ranbow_reopen(self):
        with ZipFile(self.root / "prior.zip", "w") as z:
            z.writestr("result.sing", "8 2\n")
            z.writestr("summary.tsv", "old")
        with ZipFile(self.call("ranbow-eval", ["--input", "prior.zip"])) as z:
            self.assertIn(b"all\ttotal\t1\t8\t2", z.read("summary.tsv"))

    def test_ranbow_compare_invalid(self):
        with self.assertRaises(SystemExit):
            self.compare_ranbow(["1 1"], ["1 0"], "--by-shard", "--summary-only")
        with self.assertRaises(SystemExit):
            self.compare_ranbow(["1 1"], [">>>>\tr\tx\t1\t0\t1\n"], "--summary-only")
        with self.assertRaises(SystemExit):
            self.call("ranbow-eval", ["--summary-only"])

    def test_ranbow_shards(self):
        with ZipFile(self.root / "parts.zip", "w") as z:
            for i in ["2", "10", "0"]:
                z.writestr("eval/" + i + "/ranbow.single.eval", i + "\t1\n")
            z.writestr("eval/3/ranbow.single.eval", "")
            z.writestr("eval/result.sing", "100 100\n")
        with ZipFile(self.call("ranbow-eval", ["--input", "parts.zip"])) as z:
            self.assertEqual(z.read("result.sing"), b"0\t1\n10\t1\n2\t1\n")
            self.assertIn(b"all\ttotal\t3\t12\t3\t0\t0\t0.8", z.read("summary.tsv"))
            self.assertIn(b"3\tempty\t0", z.read("summary.tsv"))

    def test_ranbow_tie(self):
        data = ">>>>\tr\tx\t3\t0\t3\n>>>>\tr\ty\t4\t1\t3\n++++\tr\tx\t3\t0\t3\n"
        (self.root / "result.sing").write_text(data)
        with ZipFile(self.call("ranbow-eval")) as z:
            self.assertEqual(
                z.read("selected.tsv").splitlines()[1], b"input\t1\t3\t0\t2"
            )
            self.assertEqual(z.read("result.sing").decode(), data)

    def test_ranbow_blocks(self):
        data = "454\n454\n 1\t01\nillumina\n 1\t00\t(1, 1)\n 1\t01\t(2, 0) <---\n"
        (self.root / "test.gz").write_bytes(gzip.compress(data.encode()))
        with ZipFile(self.call("ranbow-eval", ["--input", "test.gz"])) as z:
            self.assertEqual(
                z.read("selected.tsv").splitlines()[1], b"input\t1\t2\t0\t"
            )
            self.assertEqual(z.read("result.sing").decode(), data)

    def test_ranbow_zero(self):
        (self.root / "result.sing").write_text("0 0\n")
        with ZipFile(self.call("ranbow-eval")) as z:
            self.assertEqual(
                z.read("summary.tsv").splitlines()[-1], b"all\ttotal\t1\t0\t0\t0\t0\t"
            )

    def test_ranbow_bad(self):
        a = ">>>>\tr\tx\t3\t0\t3\n"
        b = "++++\tr\tx\t3\t0\t3\n"
        block = "454\n1 00\nillumina\n1 00 (2, 0)"
        for data in [
            "",
            "1 -2",
            "1 2 3",
            a,
            b,
            a + b.replace("x", "y"),
            a + b.replace("3", "5", 1),
            a + a.replace("r", "q") + b,
            block,
            block + " <---\n1 00 (2, 0) <---\n",
        ]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                (self.root / "result.sing").write_text(data)
                self.call("ranbow-eval")
            self.assertFalse((self.root / "eval.zip").exists())

    def test_ranbow_bad_zip(self):
        for name, data in [
            ("../1", "2 0\n"),
            ("eval/0", "3 4\n"),
            ("01", "3 0\n"),
            ("1", "454\n1 0\nillumina\n1 0 (1, 0) <---\n"),
        ]:
            with ZipFile(self.root / "parts.zip", "w") as z:
                z.writestr("0/ranbow.single.eval", "1 0\n")
                z.writestr(name + "/ranbow.single.eval", data)
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.call("ranbow-eval", ["--input", "parts.zip"])
            self.assertFalse((self.root / "eval.zip").exists())

    def test_gfa_components(self):
        with ZipFile(self.call("gfa-view")) as z:
            self.assertEqual(
                z.read("components.tsv").splitlines()[1:],
                [b"1\t2\t2\t10\t0", b"2\t1\t0\t0\t1"],
            )
            self.assertEqual(
                z.read("segments.tsv").splitlines()[1:],
                [b"a\t4\t1\t1", b"b\t6\t3\t1", b"c\t\t0\t2"],
            )
            self.assertIn(b"a\t+\tb\t-\t2M", z.read("links.tsv"))
            self.assertNotIn(b"ACTG", z.read("index.html"))

    def test_gfa_gzip_escape(self):
        data = "S\t</script>\t*\nP\tp\ta+\t*\n"
        (self.root / "g.gz").write_bytes(gzip.compress(data.encode()))
        with ZipFile(self.call("gfa-view", ["--input", "g.gz"])) as z:
            html = z.read("index.html")
            self.assertEqual(html.count(b"</script>"), 1)
            self.assertIn(b"\\u003c/script>", html)

    def test_gfa_bad_records(self):
        for bad in [
            "S\ta\t*",
            "S\tx\tG\tLN:i:4",
            "S\tx\t*\tLN:i:-2",
            "L\ta\t+\td\t-\t0M",
            "L\ta\t+\tb\t?\t*",
            "L\ta\t+\tb\t-\t12",
            "H\tVN:Z:2.0",
            "S\tx\t*\tLN:i:2\tLN:i:2",
            "S\t\t*",
        ]:
            with self.subTest(bad=bad):
                (self.root / "graph.gfa").write_text(FILES["graph.gfa"] + bad + "\n")
                with self.assertRaises(SystemExit):
                    self.call("gfa-view")
                self.assertFalse((self.root / "graph.zip").exists())

    def test_gfa_empty(self):
        (self.root / "graph.gfa").write_text("# no segments\n")
        with self.assertRaises(SystemExit):
            self.call("gfa-view")

    def test_agent(self):
        self.assertEqual(set(CASES), set(IMPORTS))
        plan = validate(
            [{"tool": k, "args": line.split()} for k, line in CASES.items()]
        )
        result = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(result["status"], "completed", result)
        for f, match in [
            ("blocks.tsv", "0\tc1&c2\tplus\t2"),
            ("spans.tsv", "X\tY\t1\t1\t10\t10"),
            ("lengths.tsv", "c\t100\t90\t-10\t5\t8\t3"),
            ("classes.tsv", "other\t2\t130\t120\t140"),
        ]:
            self.assertIn(match, (self.root / f).read_text())
        for f, flag in [("plan.zip", b"planned")]:
            with ZipFile(self.root / f) as z:
                self.assertEqual(z.namelist(), ["manifest.tsv"])
                self.assertIn(flag, z.read("manifest.tsv"))
        self.assertEqual(
            len(ET.parse(self.root / "delta.svg").findall(".//{*}circle")), 3
        )

    def test_trace_viewer(self):
        import json

        for revision in (1, 2):
            (self.root / "demo.ab1").write_bytes(trace_fixture(revision=revision))
            dest = self.call("abif-quality", ["--traces"])
            with ZipFile(dest) as z:
                html = z.read("index.html").decode()
                scores, peaks, channels = json.loads(
                    html.split('type="application/json">')[1].split("</script>")[0]
                )
                self.assertEqual(scores, [20, 30, 40])
                self.assertEqual(peaks, [1, 3, 5])
                self.assertEqual(
                    channels, [[j - i for j in range(7)] for i in range(4)]
                )
                self.assertNotIn("PBAS", html)
            dest.unlink()

    def test_invalid_traces(self):
        raw = trace_fixture()
        for bad in (
            raw[:-1],
            trace_fixture((1, 3, 7)),
            trace_fixture((1, 1, 5)),
            trace_fixture((-1, 3, 5)),
            trace_fixture(lengths=(7, 6, 7, 7)),
            raw.replace(b"DATA", b"NONE"),
            raw.replace(b"PLOC\0\0\0\2", b"PLOC\0\0\0\1"),
            raw.replace(b"DATA\0\0\0\x0a", b"DATA\0\0\0\x09"),
        ):
            (self.root / "demo.ab1").write_bytes(bad)
            with self.assertRaises(SystemExit):
                self.call("abif-quality", ["--traces"])
            self.assertFalse((self.root / "qc.zip").exists())

    def test_quality_without_traces(self):
        with self.assertRaises(SystemExit):
            self.call("abif-quality", ["--traces"])
        self.assertTrue(self.call("abif-quality").exists())

    def test_quality(self):
        for revision, scores in [
            (1, [1, 21, 30]),
            (2, [10, 20, 30, 40, 25, 31]),
            (2, [0] * 930),
        ]:
            (self.root / "demo.ab1").write_bytes(abif(scores, revision))
            dest = self.call("abif-quality")
            with ZipFile(dest) as z:
                self.assertEqual(
                    set(z.namelist()), {"quality.tsv", "summary.tsv", "quality.svg"}
                )
                self.assertEqual(
                    z.read("quality.tsv").decode().splitlines()[1:],
                    [f"{i}\t{x}" for i, x in enumerate(scores, 1)],
                )
                fields = z.read("summary.tsv").decode().splitlines()[1].split("\t")
                self.assertEqual(
                    list(map(int, fields[-2:])),
                    [sum(x >= t for x in scores) for t in (20, 30)],
                )
                self.assertAlmostEqual(
                    float(fields[1]), sum(scores) / len(scores), places=5
                )
                ET.fromstring(z.read("quality.svg"))
            dest.unlink()

    def test_invalid_quality(self):
        raw = abif([1, 2, 3, 4, 5])
        for bad in [
            raw[:5],
            raw[:-1],
            raw.replace(b"PCON", b"PBAS"),
            raw.replace(b"PCON", b"NONE"),
            raw[:26] + b"\xff" * 4 + raw[30:],
            raw[:176] + b"\xff" * 4 + raw[180:],
        ]:
            (self.root / "demo.ab1").write_bytes(bad)
            with self.assertRaises(SystemExit):
                self.call("abif-quality")
            self.assertFalse((self.root / "qc.zip").exists())

    def test_invalid(self):
        for k, name, bad in [
            ("ena-transfer", "paths.tsv", "vol1/../key"),
            ("lens-compare", "a.lens", FILES["a.lens"] * 2),
            (
                "collinearity-table",
                "blocks.txt",
                FILES["blocks.txt"].replace("N=2", "N=3"),
            ),
            ("delta-view", "values.tsv", FILES["values.tsv"].replace("0.8", "5")),
        ]:
            with self.subTest(k=k):
                fixtures(self.root)
                (self.root / name).write_text(bad)
                with self.assertRaises(SystemExit):
                    self.call(k)
                self.assertFalse((self.root / CASES[k].split()[-1]).exists())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_backends_simulated(self):
        for k, script in {
            "ascp": 'test "$1" = "-P" || exit 3\nfor x do last=$x; done\nprintf demo > "$last"',
        }.items():
            tool = self.root / k
            tool.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
            tool.chmod(0o700)
        with patch.dict(
            os.environ,
            {
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "OGGI_ENA_AUTH": str(self.root / "paths.tsv"),
            },
        ):
            with ZipFile(self.call("ena-transfer", ["--fetch"])) as z:
                self.assertEqual(len(z.namelist()), 3)
    def test_family_counts(self):
        with ZipFile(self.call("family-members")) as z:
            self.assertEqual(
                set(z.namelist()), {"members.tsv", "families.tsv", "proteins.tsv"}
            )
            self.assertEqual(
                z.read("families.tsv").splitlines()[1:],
                [b"IPR000001\tOne\t2\t\t3", b"IPR000002\tTwo\t1\t\t1"],
            )
            self.assertEqual(len(z.read("members.tsv").splitlines()), 4)
            self.assertIn(b"c\t\tno_family\t0\t0", z.read("proteins.tsv"))

    def test_family_gene_map(self):
        path = self.root / "genes.tsv"
        path.write_text("id\tgene\na\tg\nb\tg\nc\th\n")
        with ZipFile(
            self.call(
                "family-members", ["--gene-map", str(path), "--family", "IPR000001"]
            )
        ) as z:
            self.assertEqual(z.read("genes.tsv").splitlines()[1:], [b"IPR000001\tg\t2"])
            self.assertEqual(
                z.read("families.tsv").splitlines()[1:], [b"IPR000001\tOne\t2\t1\t3"]
            )
            self.assertIn(b"b\tg\tselected\t2\t1", z.read("proteins.tsv"))

    def test_family_invalid_mapping(self):
        path = self.root / "genes.tsv"
        for rows in ["a\tg\nb\th\n", "a\tg\na\th\nb\th\nc\ti\n"]:
            path.write_text("id\tgene\n" + rows)
            with self.assertRaises(SystemExit):
                self.call("family-members", ["--gene-map", str(path)])
            self.assertFalse((self.root / "families.zip").exists())

    def test_family_bad_metadata(self):
        for extra in [
            "a\tIPR000001\tdomain\tOne",
            "a\tIPR000001\tfamily\tDifferent",
            "a\tSM00123\tfamily\tOther",
        ]:
            (self.root / "families.tsv").write_text(
                FILES["families.tsv"] + extra + "\n"
            )
            with self.assertRaises(SystemExit):
                self.call("family-members")
            self.assertFalse((self.root / "families.zip").exists())

    def test_family_no_matches(self):
        for n in [3, 2]:
            with ZipFile(self.root / "bundle.zip", "w") as z:
                z.writestr(
                    "summary.tsv",
                    f"id\tdatabase\tstatus\tentries\tfragments\na\tinterpro\tmatched\t1\t{n}\nb\tinterpro\tmatched\t2\t2\nc\tinterpro\tmatched\t1\t1\nd\tinterpro\tno_match\t0\t0\n",
                )
                z.writestr("matches.tsv", FILES["families.tsv"])
            args = ["--input", "bundle.zip", "--family", "IPR000002"]
            if n == 3:
                with self.assertRaises(SystemExit):
                    self.call("family-members", args)
                self.assertFalse((self.root / "families.zip").exists())
            else:
                with ZipFile(self.call("family-members", args)) as z:
                    self.assertIn(b"d\t\tno_match\t0\t0", z.read("proteins.tsv"))
                    self.assertIn(b"a\t\tnot_selected\t1\t0", z.read("proteins.tsv"))

    def test_family_filter(self):
        for target in ["ipr000001", "IPR000003", "IPR1", "IPR000099"]:
            with self.assertRaises(SystemExit):
                self.call("family-members", ["--family", target])
            self.assertFalse((self.root / "families.zip").exists())

    def test_plant_arrays(self):
        import random

        rng = random.Random(56)

        def array(period):
            return "".join(rng.choices("ACGT", k=period)) * (120000 // period)

        seq = "N" * 10000 + array(150) + array(200) + "A" * 20000
        data = (
            ">chr&1 detail\n"
            + "\n".join(seq[i : i + 83].lower() for i in range(0, len(seq), 83))
            + "\n"
        )
        (self.root / "input.fa.gz").write_bytes(gzip.compress(data.encode()))
        with ZipFile(self.call("plant-landmarks", ["--input", "input.fa.gz"])) as z:
            self.assertEqual(
                z.read("candidates.tsv").decode().splitlines()[1:],
                [
                    "chr&1\t10000\t130000\t120000\t150\t1.000000",
                    "chr&1\t130000\t250000\t120000\t200\t1.000000",
                ],
            )
            self.assertIn(b"chr&1\t270000\t10000\t2\t0\n", z.read("chromosomes.tsv"))
            self.assertIn(b"chr&amp;1", z.read("overview.svg"))
            ET.fromstring(z.read("overview.svg"))

    def test_plant_no_signal(self):
        (self.root / "plant.fa").write_text(
            ">a\n"
            + "ACGT" * 30000
            + "\n>b\n"
            + "N" * 140000
            + "\n>c\n"
            + "TTTAGGG" * 20000
            + "\n"
        )
        with ZipFile(self.call("plant-landmarks", ["-o", "no.zip"])) as z:
            self.assertEqual(len(z.read("candidates.tsv").splitlines()), 1)
            self.assertEqual(len(z.read("ends.tsv").splitlines()), 2)

    def test_plant_terminal_windows(self):
        data = (
            ">a\n"
            + "N" * 3
            + "CCCTAAA" * 5
            + "N" * 30000
            + "TTTAGGG" * 7
            + "NN\n>b\n"
            + "CCCTAAA" * 4
            + "N" * 15
            + "TTTAGGG" * 4
            + "\n"
        )
        (self.root / "plant.fa").write_text(data)
        with ZipFile(self.call("plant-landmarks")) as z:
            self.assertEqual(
                z.read("ends.tsv").decode().splitlines()[1:],
                ["a\tleft\t3\t38\t5\t3", "a\tright\t30038\t30087\t7\t2"],
            )
            self.assertEqual(
                len(ET.fromstring(z.read("overview.svg")).findall(".//{*}circle")), 2
            )

    def test_plant_default(self):
        args = command_parser("plant-landmarks").parse_args(
            [
                "--input",
                str(self.root / "plant.fa"),
                "-o",
                str(self.root / "default.zip"),
            ]
        )
        args.func(args)
        with ZipFile(args.output) as z:
            self.assertNotIn("ends.tsv", z.namelist())
            self.assertTrue(z.read("chromosomes.tsv").endswith(b"\t0\t\n"))

    def test_plant_invalid_assembly(self):
        for data in ["", ">x\nA\n>x\nC\n", ">x\n>x2\nC", ">x\nA*G", "ACTG"]:
            (self.root / "plant.fa").write_text(data)
            with self.assertRaises(SystemExit):
                self.call("plant-landmarks")
            self.assertFalse((self.root / "plant.zip").exists())

    def run_catalog(self, ids, rows, options=()):
        (self.root / "paths.tsv").write_text(ids)
        table = self.root / "catalog.tsv"
        table.write_text(
            "run_accession\tfastq_ftp\tfastq_bytes\tfastq_md5\n"
            + rows.replace("HASH", "fe01ce2a7fbac8fafaed7c982a04e229")
        )
        return self.call("ena-transfer", ["--run-catalog", str(table), *options])

    def test_ena_catalog_map(self):
        rows = "SRR000123\tvol1/b;vol1/a\t4;4\tHASH;HASH\nERR000123\tvol1/b\t4\tHASH\nDRR000123\tvol1/c\t4\tHASH\n"
        with (
            patch(
                "oggi.plugins.rust_suite.resolve_program",
                side_effect=AssertionError("offline"),
            ),
            ZipFile(self.run_catalog("srr000123\nERR000123\nSRR000123", rows)) as z,
        ):
            self.assertEqual(z.read("runs.tsv").count(b"catalog"), 2)
            self.assertEqual(z.read("manifest.tsv").count(b"planned"), 2)
            self.assertEqual(z.read("run-files.tsv").count(b"00002-b"), 2)
            self.assertIn(b"fastq\t2\t8", z.read("runs.tsv"))
            self.assertNotIn(b"DRR", z.read("catalog.tsv"))
            (self.root / "paths.tsv").write_bytes(z.read("catalog.tsv"))
            manifest = z.read("manifest.tsv")
        with ZipFile(self.call("ena-transfer", ["-o", "replay.zip"])) as z:
            self.assertEqual(z.read("manifest.tsv"), manifest)

    def test_ena_catalog_errors(self):
        for rows in [
            "",
            "SRR000123\t\t\t\n",
            "SRR000123\tvol1/a\t4\t\n",
            "SRR000123\tvol1/a\t4\tHASH\nSRR000123\tvol1/b\t4\tHASH\n",
        ]:
            with self.subTest(rows=rows), self.assertRaises(SystemExit):
                self.run_catalog("SRR000123", rows)
            self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_catalog_reuse(self):
        previous = self.ena_cache()
        with ZipFile(
            self.run_catalog("SRR000123", "SRR000123\tvol1/b\t4\tHASH\n", previous)
        ) as z:
            self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))
            self.assertEqual(z.read("00001-b"), b"demo")

    def run_lookup(self, ids, reply, extra=()):
        tool = self.root / "curl"
        tool.write_text("""#!/bin/sh
set -eu
while [ "$1" != "--output" ]; do shift; done
echo "$3" >> "$(dirname "$0")/calls"
case "$3" in
https://www.ebi.ac.uk/ena/portal/api/filereport*) cp "$(dirname "$0")/reply" "$2";;
https://ftp.sra.ebi.ac.uk/vol1/b) printf demo > "$2";;
*) exit 7;;
esac
""")
        tool.chmod(0o700)
        (self.root / "reply").write_text(
            "run_accession\tfastq_ftp\tfastq_bytes\tfastq_md5\n"
            + reply.replace("HASH", "fe01ce2a7fbac8fafaed7c982a04e229")
        )
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=str(tool)):
            return self.run_catalog(
                ids, "SRR000123\tvol1/a\t4\tHASH\n", ["--resolve-runs", *extra]
            )

    def test_ena_lookup_merge(self):
        with ZipFile(
            self.run_lookup(
                "SRR000123\nERR000124\nerr000124", "ERR000124\tvol1/b\t4\tHASH\n"
            )
        ) as z:
            self.assertIn(b"ERR000124\tena", z.read("runs.tsv"))
            self.assertIn(b"SRR000123\tcatalog", z.read("runs.tsv"))
            self.assertEqual(z.read("manifest.tsv").count(b"planned"), 2)
        calls = (self.root / "calls").read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn("accession=ERR000124&result=read_run", calls[0])

    def test_ena_lookup_fetch(self):
        with ZipFile(
            self.run_lookup(
                "ERR000124",
                "ERR000124\tvol1/b\t4\tHASH\n",
                ["--fetch", "--protocol", "https"],
            )
        ) as z:
            self.assertEqual(z.read("00001-b"), b"demo")
            self.assertIn(b"size+md5", z.read("manifest.tsv"))

    def test_ena_lookup_invalid(self):
        for text in [
            "ERR123",
            "ERR000123&fields=abc",
            "SRR000123\nhttps://example.com",
            "\n".join(f"DRR{i:06d}" for i in range(101)),
        ]:
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.run_lookup(text, "")
        self.assertFalse((self.root / "calls").exists())

    def test_ena_lookup_mismatch(self):
        for reply in [
            "",
            "DRR000124\tvol1/b\t4\tHASH\n",
            "ERR000124\tvol1/../x\t4\tHASH\n",
            "ERR000124\tvol1/a\t5\tHASH\n",
        ]:
            with self.subTest(reply=reply), self.assertRaises(SystemExit):
                self.run_lookup("ERR000124\nSRR000123", reply)
            self.assertFalse((self.root / "plan.zip").exists())

    def ena_cache(self, content=b"demo", name="00009-b", metadata=True):
        old = self.root / "old.zip"
        with ZipFile(old, "w") as z:
            z.writestr(
                "manifest.tsv",
                "remote\tlocal\tstatus\nvol1/b\t" + name + "\tretrieved\n",
            )
            z.writestr(name, content)
        digest = "fe01ce2a7fbac8fafaed7c982a04e229"
        (self.root / "paths.tsv").write_text(
            "fastq_ftp\tfastq_bytes\tfastq_md5\n"
            + f"vol1/a;vol1/b\t4;4\t{digest};{digest}\n"
            if metadata
            else "vol1/b\n"
        )
        return ["--reuse", str(old)]

    def cached_paths(self, paths):
        opts = self.ena_cache()
        digest = "fe01ce2a7fbac8fafaed7c982a04e229"
        (self.root / "paths.tsv").write_text(
            "fastq_ftp\tfastq_bytes\tfastq_md5\n"
            + "".join(f"vol1/{x}\t4\t{digest}\n" for x in paths)
        )
        return opts + ["--fetch"]

    def test_ena_full_cache_without_client(self):
        for protocol in ("https", "aspera"):
            with (
                self.subTest(protocol=protocol),
                patch.dict(os.environ, {"OGGI_ENA_AUTH": ""}),
                patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
                ZipFile(
                    self.call(
                        "ena-transfer",
                        self.cached_paths("b")
                        + ["--protocol", protocol, "-o", protocol + ".zip"],
                    )
                ) as z,
            ):
                self.assertEqual(z.read("00001-b"), b"demo")
                self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))
                self.assertNotIn("retry.tsv", z.namelist())

    def test_ena_partial_cache_without_auth(self):
        with patch.dict(os.environ, {"OGGI_ENA_AUTH": ""}):
            opts = self.cached_paths("abc")
            with self.assertRaisesRegex(SystemExit, "OGGI_ENA_AUTH"):
                self.call("ena-transfer", opts)
            self.assertFalse((self.root / "plan.zip").exists())
            with ZipFile(self.call("ena-transfer", opts + ["--keep-completed"])) as z:
                self.assertIn(b"auth_unconfigured", z.read("manifest.tsv"))
                self.assertIn(b"not_attempted", z.read("manifest.tsv"))
                self.assertEqual(z.read("00002-b"), b"demo")
                self.assertEqual(len(z.read("retry.tsv").splitlines()), 3)

    def test_ena_bad_cache_precedes_auth(self):
        opts = self.cached_paths("ab")
        self.ena_cache(b"junk")
        with (
            patch.dict(os.environ, {"OGGI_ENA_AUTH": ""}),
            self.assertRaisesRegex(SystemExit, "MD5 mismatch"),
        ):
            self.call("ena-transfer", opts + ["--keep-completed"])
        self.assertFalse((self.root / "plan.zip").exists())

    def fallback_clients(self, script='printf demo > "$2"'):
        tool = self.root / "curl"
        tool.write_text(
            '#!/bin/sh\nset -eu\ntest -z "${OGGI_ENA_AUTH:-}"\n'
            'while [ "$1" != --output ];do shift;done\n'
            'test ! -e "$2"\n'
            'echo "$3" >> "$0.calls"\n' + script + "\n"
        )
        tool.chmod(0o700)
        return patch.dict(
            os.environ,
            {
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "OGGI_ENA_AUTH": "",
            },
        )

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_switch_once(self):
        opts = self.cached_paths("abcd") + ["--https-fallback"]
        with (
            self.fallback_clients(),
            self.ascp_fixture(
                'printf partial > "$7"; echo "private SSH authentication failed" >&2; exit 1'
            ),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            rows = z.read("fallback.tsv").decode().splitlines()
            self.assertEqual(len(rows), 4)
            self.assertIn(
                "auth_failed\tauth_failed\thttps\tretrieved\tsize+md5", rows[1]
            )
            self.assertIn("auth_failed\tnot_attempted\thttps", rows[2])
            self.assertNotIn("private", "".join(rows))
            self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))
            self.assertNotIn("retry.tsv", z.namelist())
            self.assertEqual(z.read("00001-a"), b"demo")
        self.assertEqual(len((self.root / "ascp.calls").read_text().splitlines()), 1)
        self.assertEqual(
            (self.root / "curl.calls").read_text().splitlines(),
            ["https://ftp.sra.ebi.ac.uk/vol1/" + k for k in "acd"],
        )

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_switch_no_auth(self):
        self.cached_paths("ac")
        with (
            self.fallback_clients(),
            ZipFile(self.call("ena-transfer", ["--fetch", "--https-fallback"])) as z,
        ):
            self.assertEqual(z.read("manifest.tsv").count(b"retrieved\thttps"), 2)
            self.assertIn(b"auth_unconfigured", z.read("fallback.tsv"))

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_switch_integrity(self):
        opts = self.cached_paths("ab") + ["--https-fallback", "--keep-completed"]
        with (
            self.fallback_clients('printf nope > "$2"'),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            self.assertIn(b"md5_mismatch", z.read("fallback.tsv"))
            self.assertIn(b"vol1/a", z.read("retry.tsv"))
            self.assertNotIn("00001-a", z.namelist())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_no_switch_on_bad_data(self):
        opts = self.cached_paths("ab") + ["--https-fallback"]
        with (
            self.fallback_clients(),
            self.ascp_fixture('printf nope > "$7"'),
            self.assertRaisesRegex(SystemExit, "MD5 mismatch"),
        ):
            self.call("ena-transfer", opts)
        self.assertFalse((self.root / "curl.calls").exists())
        self.assertFalse((self.root / "plan.zip").exists())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_no_switch_on_success(self):
        opts = self.cached_paths("ab") + ["--https-fallback"]
        with (
            self.fallback_clients(),
            self.ascp_fixture('printf demo > "$7"'),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            self.assertNotIn("fallback.tsv", z.namelist())
            self.assertIn(b"retrieved\taspera", z.read("manifest.tsv"))
        self.assertFalse((self.root / "curl.calls").exists())

    def test_ena_switch_cached(self):
        opts = self.cached_paths("b") + ["--https-fallback"]
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            self.assertNotIn("fallback.tsv", z.namelist())
            self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))

    def test_ena_switch_requires_checks(self):
        (self.root / "paths.tsv").write_text("vol1/a\n")
        with (
            patch(
                "oggi.plugins.rust_suite.resolve_program", return_value="/usr/bin/false"
            ),
            self.assertRaisesRegex(SystemExit, "size and MD5"),
        ):
            self.call("ena-transfer", ["--fetch", "--https-fallback"])
        self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_switch_options(self):
        for opts in [
            [],
            ["--fetch", "--protocol", "https"],
            ["--fetch", "--rate-mbps", "10"],
        ]:
            with (
                self.subTest(opts=opts),
                patch(
                    "oggi.plugins.rust_suite.resolve_program",
                    return_value="/usr/bin/false",
                ),
                self.assertRaisesRegex(SystemExit, "--https-fallback"),
            ):
                self.call("ena-transfer", opts + ["--https-fallback"])

    def ascp_fixture(self, script):
        tool = self.root / "ascp"
        tool.write_text(
            '#!/bin/sh\nset -eu\ntest "$5" = "-L-"\necho "$6" >> "$0.calls"\n'
            + script
            + "\n"
        )
        tool.chmod(0o700)
        return patch.dict(
            os.environ,
            {
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "OGGI_ENA_AUTH": str(self.root / "paths.tsv"),
            },
        )

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_auth_failure_stops_batch(self):
        opts = self.cached_paths("abcd") + ["--keep-completed"]
        with (
            self.ascp_fixture(
                'echo "private-path SSH Authentication Failed" >&2\nexit 1'
            ),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            manifest = z.read("manifest.tsv")
            self.assertEqual(manifest.count(b"auth_failed"), 1)
            self.assertEqual(manifest.count(b"not_attempted"), 2)
            self.assertIn(b"reused\tlocal", manifest)
            self.assertEqual(len(z.read("retry.tsv").splitlines()), 4)
            self.assertNotIn(b"vol1/b", z.read("retry.tsv"))
            self.assertNotIn(b"private-path", b"".join(z.read(n) for n in z.namelist()))
            self.assertEqual(z.read("00002-b"), b"demo")
        self.assertEqual(len((self.root / "ascp.calls").read_text().splitlines()), 1)

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_auth_rejected_no_output(self):
        self.cached_paths("acd")
        with (
            self.ascp_fixture('echo "private-path SSH authentication failed"\nexit 1'),
            self.assertRaisesRegex(SystemExit, "SSH authentication failed") as cm,
        ):
            self.call("ena-transfer", ["--fetch", "--keep-completed"])
        self.assertNotIn("private-path", str(cm.exception))
        self.assertFalse((self.root / "plan.zip").exists())
        self.assertEqual(len((self.root / "ascp.calls").read_text().splitlines()), 1)

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_ordinary_failure_continues(self):
        opts = self.cached_paths("abc") + ["--keep-completed"]
        with (
            self.ascp_fixture(
                'case "$6" in */a) echo unavailable >&2;exit 2;; *) printf demo > "$7";; esac'
            ),
            ZipFile(self.call("ena-transfer", opts)) as z,
        ):
            self.assertIn(b"transfer_error", z.read("manifest.tsv"))
            self.assertEqual(z.read("00003-c"), b"demo")
            self.assertEqual(len(z.read("retry.tsv").splitlines()), 2)
        self.assertEqual(len((self.root / "ascp.calls").read_text().splitlines()), 2)

    def test_ena_reuse(self):
        with ZipFile(self.call("ena-transfer", self.ena_cache())) as z:
            self.assertEqual(z.read("00002-b"), b"demo")
            self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))
            self.assertNotIn(b"vol1/b", z.read("retry.tsv"))
            (self.root / "paths.tsv").write_bytes(z.read("retry.tsv"))
        with ZipFile(self.call("ena-transfer", ["-o", "next.zip"])) as z:
            self.assertIn(b"vol1/a", z.read("manifest.tsv"))

    def test_ena_reuse_bad(self):
        for item, reason in [
            ({"content": b"junk"}, "MD5 mismatch"),
            ({"content": b"x"}, "file size"),
            ({"name": "../b"}, "filename"),
            ({"metadata": False}, "both bytes and MD5"),
        ]:
            with self.subTest(item=item), self.assertRaisesRegex(SystemExit, reason):
                self.call("ena-transfer", self.ena_cache(**item))
            self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_reuse_duplicate(self):
        import warnings

        opts = self.ena_cache()
        with warnings.catch_warnings(), ZipFile(opts[1], "a") as z:
            warnings.simplefilter("ignore", UserWarning)
            z.writestr("00009-b", b"demo")
        with self.assertRaisesRegex(SystemExit, "Duplicate"):
            self.call("ena-transfer", opts)

    def test_ena_reuse_flags(self):
        for opts in [
            ["--keep-completed"],
            ["--rate-mbps", "2"],
            ["--rate-mbps", "-1", "--fetch"],
            ["--fetch", "--protocol", "https", "--rate-mbps", "10"],
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.call("ena-transfer", opts)

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_keep_retry(self):
        self.ena_cache()
        tool = self.root / "ascp"
        tool.write_text("""#!/bin/sh
set -eu
test "$5" = "-L-" && test "$6" = "-l" && test "$7" = "42m" || exit 1
case "$8" in
 */a) printf demo > "$9";;
 */b) printf junk > "$9";;
 *) exit 2;;
esac
""")
        tool.chmod(0o700)
        opts = ["--fetch", "--rate-mbps", "42"]
        with patch.dict(
            os.environ,
            {
                "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                "OGGI_ENA_AUTH": str(self.root / "paths.tsv"),
            },
        ):
            with self.assertRaisesRegex(SystemExit, "MD5 mismatch"):
                self.call("ena-transfer", opts)
            self.assertFalse((self.root / "plan.zip").exists())
            with ZipFile(self.call("ena-transfer", opts + ["--keep-completed"])) as z:
                self.assertIn(b"md5_mismatch", z.read("manifest.tsv"))
                self.assertEqual(z.read("00001-a"), b"demo")
                self.assertNotIn("00002-b", z.namelist())
                self.assertIn(b"vol1/b", z.read("retry.tsv"))
            tool.write_text("#!/bin/sh\nexit 2\n")
            with self.assertRaisesRegex(SystemExit, "All ENA"):
                self.call("ena-transfer", opts + ["--keep-completed", "-o", "none.zip"])
            self.assertFalse((self.root / "none.zip").exists())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_reuse_fetch_only_missing(self):
        opts = self.ena_cache()
        tool = self.root / "curl"
        tool.write_text("""#!/bin/sh
set -eu
while [ "$1" != "--output" ]; do shift; done
test "$3" = "https://ftp.sra.ebi.ac.uk/vol1/a"
printf demo > "$2"
""")
        tool.chmod(0o700)
        with (
            patch.dict(
                os.environ, {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
            ),
            ZipFile(
                self.call("ena-transfer", opts + ["--fetch", "--protocol", "https"])
            ) as z,
        ):
            self.assertIn(b"reused\tlocal", z.read("manifest.tsv"))
            self.assertIn(b"retrieved\thttps", z.read("manifest.tsv"))
            self.assertNotIn("retry.tsv", z.namelist())

    def test_ena_group_selection(self):
        (self.root / "paths.tsv").write_text(
            "fastq_ftp\tsra_aspera\tsra_ftp\tsra_bytes\tsubmitted_ftp\tsubmitted_bytes\n"
            "vol1/a\tfasp.sra.ebi.ac.uk:/vol1/b\tftp.sra.ebi.ac.uk/vol1/b\t9\tvol1/c\t7\n"
            "vol1/a\t\tvol1/d\t12\tvol1/c\t7\n"
        )
        for group, expected in [
            ("fastq", [("vol1/a", "")]),
            ("sra", [("vol1/b", "9"), ("vol1/d", "12")]),
            ("submitted", [("vol1/c", "7")]),
        ]:
            with ZipFile(
                self.call("ena-transfer", ["--file-group", group, "-o", group + ".zip"])
            ) as z:
                self.assertEqual(z.namelist(), ["manifest.tsv"])
                rows = [
                    r.split("\t")
                    for r in z.read("manifest.tsv").decode().splitlines()[1:]
                ]
                self.assertEqual([(r[0], r[4]) for r in rows], expected)

    def test_ena_conflicting_columns(self):
        for row in [
            "vol1/a\tvol1/b",
            "vol1/a;vol1/b\tvol1/b;vol1/a",
            "vol1/a;vol1/b\tvol1/a",
            "\t",
        ]:
            (self.root / "paths.tsv").write_text("sra_aspera\tsra_ftp\n" + row + "\n")
            with self.assertRaises(SystemExit):
                self.call("ena-transfer", ["--file-group", "sra"])
            self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_missing_group(self):
        for report in [
            "fastq_ftp\nvol1/file\n",
            "vol1/file\n",
            "submitted_ftp\tsubmitted_bytes\n\t123\n",
        ]:
            (self.root / "paths.tsv").write_text(report)
            with self.assertRaises(SystemExit):
                self.call("ena-transfer", ["--file-group", "submitted"])
            self.assertFalse((self.root / "plan.zip").exists())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_bounded_fetch(self):
        tool = self.root / "ascp"
        tool.write_text("#!/bin/sh\nexec sleep 10\n")
        tool.chmod(0o700)
        with (
            patch.dict(
                os.environ,
                {
                    "PATH": str(self.root) + os.pathsep + os.environ["PATH"],
                    "OGGI_ENA_AUTH": str(self.root / "paths.tsv"),
                },
            ),
            self.assertRaisesRegex(SystemExit, "timed out"),
        ):
            self.call("ena-transfer", ["--fetch", "--timeout-seconds", "1"])
        self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_explicit_auth(self):
        with (
            patch.dict(os.environ, {"OGGI_ENA_AUTH": ""}),
            patch(
                "oggi.plugins.rust_suite.resolve_program", return_value="/usr/bin/false"
            ),
            self.assertRaisesRegex(SystemExit, "OGGI_ENA_AUTH"),
        ):
            self.call("ena-transfer", ["--fetch"])
        self.assertFalse((self.root / "plan.zip").exists())

    def test_ena_report_errors(self):
        for bad in [
            "fastq_aspera\tfastq_bytes\nvol1/a;vol1/b\t4\n",
            "fastq_ftp\tfastq_md5\nvol1/a\tbad\n",
            "fastq_ftp\tfastq_bytes\nvol1/a\t4\nvol1/a\t5\n",
            "fastq_ftp\tfastq_ftp\nvol1/a\tvol1/b\n",
            "vol1/../other\n",
            "ftp.sra.ebi.ac.uk.evil/vol1/a\n",
            "vol1/a?b\n",
        ]:
            (self.root / "paths.tsv").write_text(bad)
            with self.assertRaises(SystemExit):
                self.call("ena-transfer")
            self.assertFalse((self.root / "plan.zip").exists())

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_ena_integrity(self):
        tool = self.root / "curl"
        tool.write_text("""#!/bin/sh
set -eu
test "$1" = "-q"
while [ "$1" != "--output" ]; do shift; done
test "$3" = "https://ftp.sra.ebi.ac.uk/vol1/a"
printf demo > "$2"
""")
        tool.chmod(0o700)
        with patch.dict(
            os.environ, {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        ):
            digest = "fe01ce2a7fbac8fafaed7c982a04e229"
            for n, md in [(4, "0" * 32), (5, digest), (4, digest.upper())]:
                (self.root / "paths.tsv").write_text(
                    f"fastq_ftp\tfastq_bytes\tfastq_md5\nftp.sra.ebi.ac.uk/vol1/a\t{n}\t{md}\n"
                )
                opts = ["--protocol", "https", "--fetch"]
                if n != 4 or md.lower() != digest:
                    with self.assertRaises(SystemExit):
                        self.call("ena-transfer", opts)
                    self.assertFalse((self.root / "plan.zip").exists())
                else:
                    with ZipFile(self.call("ena-transfer", opts)) as z:
                        self.assertEqual(z.read("00001-a"), b"demo")
                        self.assertIn(b"size+md5", z.read("manifest.tsv"))

    def test_ena_pairing(self):
        (self.root / "paths.tsv").write_text(
            "fastq_aspera\tfastq_bytes\nvol1/b;vol1/a\t5;4\nvol1/b\t5\n"
        )
        with ZipFile(self.call("ena-transfer")) as z:
            rows = z.read("manifest.tsv").decode().splitlines()[1:]
            self.assertEqual(
                [(r.split("\t")[0], r.split("\t")[4]) for r in rows],
                [("vol1/a", "4"), ("vol1/b", "5")],
            )

    def test_relative_values(self):
        import csv
        from io import StringIO

        with ZipFile(self.call("relative-expression")) as z:

            def read(k):
                return list(
                    csv.DictReader(StringIO(z.read(k).decode()), delimiter="\t")
                )

            sample = read("samples.tsv")
            group = read("groups.tsv")
            self.assertEqual(
                [float(x["ratio"]) for x in sample], [2, 0.5, 8, 2, 1, 0.25]
            )
            self.assertEqual(
                [float(x["geometric_ratio"]) for x in group], [1, 4, 1, 0.25]
            )
            self.assertAlmostEqual(float(group[1]["sd_delta_ct"]), 2**0.5)
            self.assertEqual(group[-1]["sd_delta_ct"], "NA")
            self.assertEqual(
                [x["sample"] for x in sample], ["s1", "s2", "s3", "s4", "s2", "s4"]
            )

    def test_relative_reject(self):
        data = FILES["relative.tsv"]
        for bad in [
            data + "s1\tA\tx\t3\n",
            data.replace("s2\tA\ty", "s2\tB\ty"),
            data.replace("s2\tA\ty\t-2\n", ""),
            data.replace("s4\tB\ty\t0\n", ""),
            data.replace("-2", "NaN"),
            data.replace("-2", "-2000"),
            data.replace("-2", "2000"),
            data.replace("-2", ""),
            data.replace("\ty\t", "\t\t"),
        ]:
            (self.root / "relative.tsv").write_text(bad)
            with self.assertRaises(SystemExit):
                self.call("relative-expression")
            self.assertFalse((self.root / "relative.zip").exists())

    def family_report(self, codes, *extra):
        src = self.root / "panel.txt"
        src.write_text(codes)
        with ZipFile(
            self.call("family-members", ["--family-list", str(src), *extra])
        ) as z:
            return {f: z.read(f).decode() for f in z.namelist()}

    def test_family_set_any(self):
        files = self.family_report("IPR000003\nIPR000001\nIPR000001\nIPR000099\n")
        self.assertIn("IPR000003\tThree\tnot_family\t0\t0", files["targets.tsv"])
        self.assertIn("IPR000099\t\tabsent\t0\t0", files["targets.tsv"])
        self.assertEqual(
            files["protein-matrix.tsv"].splitlines(),
            [
                "id\tIPR000001\tIPR000003\tIPR000099",
                "a\t1\t0\t0",
                "b\t1\t0\t0",
                "c\t0\t0\t0",
            ],
        )

    def test_family_set_all(self):
        files = self.family_report("IPR000001\nIPR000002\n", "--require-all")
        self.assertEqual(
            files["members.tsv"].splitlines()[1:],
            ["IPR000001\tb\t\t1", "IPR000002\tb\t\t1"],
        )
        self.assertIn("IPR000001\tOne\tfamily\t2\t1", files["targets.tsv"])

    def test_family_set_distinct_isoforms(self):
        mapping = self.root / "map.tsv"
        mapping.write_text("id\tgene\na\tx\nb\tx\nc\ty\n")
        (self.root / "families.tsv").write_text(
            FILES["families.tsv"].replace("b\tIPR000001\tfamily\tOne\n", "")
        )
        files = self.family_report(
            "IPR000001\nIPR000002\n", "--require-all", "--gene-map", str(mapping)
        )
        self.assertEqual(len(files["members.tsv"].splitlines()), 1)
        self.assertIn("x\t1\t1", files["gene-matrix.tsv"])
        self.assertEqual(len(files["genes.tsv"].splitlines()), 1)

    def mixed_family_bundle(self, broken=False):
        with ZipFile(self.root / "combined.zip", "w") as z:
            z.writestr(
                "summary.tsv",
                "id\tdatabase\tstatus\tentries\tlocations\tfragments\na\tinterpro\tmatched\t1\t1\t1\na\tsmart\tmatched\t1\t1\t1\nb\tsmart\tmatched\t1\t1\t1\nc\tinterpro\tno_match\t0\t0\t0\n",
            )
            z.writestr(
                "matches.tsv",
                "id\tdatabase\tentry\ttype\tname\tinterpro\tlocation\tfragment\tstart\tend\tlength\na\tinterpro\tIPR000001\tfamily\tOne\tIPR000001\t1\t1\t1\t4\t9\na\tsmart\tSM1\tfamily\tFake\tIPR000002\t1\t1\t1\t4\t9\n"
                + (
                    ""
                    if broken
                    else "b\tsmart\tSM1\tdomain\tExample\tIPR000001\t1\t1\t1\t4\t9\n"
                ),
            )

    def test_family_mixed(self):
        self.mixed_family_bundle()
        files = self.family_report("IPR000001\nIPR000002\n", "--input", "combined.zip")
        self.assertIn("b\tNA\tNA", files["protein-matrix.tsv"])
        self.assertIn("c\t0\t0", files["protein-matrix.tsv"])
        self.assertIn("b\t\tnot_reported", files["proteins.tsv"])
        self.assertIn("c\t\tno_match", files["proteins.tsv"])
        self.assertEqual(files["members.tsv"].splitlines()[1:], ["IPR000001\ta\t\t1"])

    def test_family_mixed_incomplete(self):
        self.mixed_family_bundle(True)
        with self.assertRaises(SystemExit):
            self.call("family-members", ["--input", "combined.zip"])
        self.assertFalse((self.root / "families.zip").exists())

    def test_family_options(self):
        for value in ["", "IPR001", "SM01234", "IPR000001\ninvalid"]:
            with self.assertRaises(SystemExit):
                self.family_report(value)
        with self.assertRaises(SystemExit):
            self.family_report("IPR000001", "--family", "IPR000001")
        with self.assertRaises(SystemExit):
            self.call("family-members", ["--require-all"])

    def catalog_diff(self, old, *opts):
        previous = self.root / "prior.meme.gz"
        previous.write_bytes(gzip.compress(old.encode()))
        with ZipFile(self.call("motif-crosswalk", ["--previous-catalog", str(previous), *opts])) as z:
            return {k: z.read(k) for k in z.namelist()}

    def test_crosswalk_catalog_counts(self):
        (self.root / "old.tsv").write_text("target\tsource\nX\tA\nY\tC\nY\tA\n旧\tB\n")
        old = FILES["test.meme"].replace("2 A", "5 A").replace("3 B", "3 C")
        data = self.catalog_diff(old, "--other", "old.tsv")
        lines = data["revision-summary.tsv"].decode().splitlines()
        self.assertEqual(lines[1:], ["X\t2\t2\t2\t2\t1\t1\t1\t0\t0",
                                     "Y\t4\t3\t2\t3\t2\t1\t2\t1\t1",
                                     "Z\t0\t0\t0\t0\t0\t0\t0\t0\t0",
                                     "旧\t0\t1\t0\t0\t0\t0\t0\t0\t0"])
        self.assertIn(b"Y\t3\tC\tB\tretained\ttrue", data["annotation-changes.tsv"])
        self.assertIn(b"X\t5\tA\t\tremoved\ttrue", data["annotation-changes.tsv"])
        self.assertNotIn(b"MOTIF 5", data["selected.meme"])

    def test_crosswalk_catalog_only(self):
        data = self.catalog_diff(FILES["test.meme"].replace("3 B", "3 C"))
        self.assertNotIn("pair-changes.tsv", data)
        self.assertIn(b"Y\t2\t3\t2\t3\t2\t1\t0\t0\t0", data["revision-summary.tsv"])

    def test_crosswalk_catalog_line_endings(self):
        data = self.catalog_diff("\ufeff" + FILES["test.meme"].replace("\n", "\r\n").rstrip())
        self.assertEqual(data["catalog-changes.tsv"].count(b"unchanged\tfalse"), 4)
        self.assertEqual(data["annotation-changes.tsv"].count(b"retained\tfalse"), 5)

    def test_crosswalk_catalog_body(self):
        data = self.catalog_diff(FILES["test.meme"].replace("1 A\n", "1 A\n# previous note\n"))
        self.assertIn(b"1\tA\tA\tmodified\ttrue", data["catalog-changes.tsv"])
        self.assertIn(b"X\t2\t2\t2\t2\t2\t0\t0\t1\t0", data["revision-summary.tsv"])
        self.assertNotIn(b"previous note", b"".join(data.values()))

    def test_crosswalk_catalog_primary(self):
        (self.root / "pairs85.tsv").write_text("source\ttarget\n1\tX\n")
        data = self.catalog_diff(FILES["test.meme"].replace("1 A", "1 B"), "--key", "motif")
        self.assertIn(b"X\t1\t1\t1\tretained\ttrue", data["annotation-changes.tsv"])
        self.assertIn(b"1\tB\tA\trenamed\tfalse", data["catalog-changes.tsv"])

    def test_crosswalk_catalog_reject(self):
        for bad in ["", FILES["test.meme"].replace("2 A", "1 A"), "MEME version 4\nMOTIF 2\n"]:
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                self.catalog_diff(bad)
            self.assertFalse((self.root / "joined.zip").exists())

    def test_crosswalk_catalog_baseline(self):
        (self.root / "old.tsv").write_text("source\ttarget\nA\tZ\n")
        data = self.catalog_diff(FILES["test.meme"].replace("2 A", "5 C"), "--other", "old.tsv")
        with ZipFile(self.call("motif-crosswalk", ["--other", "old.tsv", "-o", "baseline.zip"])) as z:
            for name in z.namelist():
                self.assertEqual(z.read(name), data[name])

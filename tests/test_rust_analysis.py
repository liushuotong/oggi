"""Third-wave contracts, offline synthetic fixtures and independent references."""

import json
import shlex
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from oggi import command_parser
from oggi.agents.agents.desktop_workflow import prepare
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.readiness import inspect_plan
from oggi.agents.execution.executor import execute
from oggi.agents.tools import categories, registry
from oggi.plugins.rust_suite import FILES as RECORDS
from oggi.plugins.rust_suite import STATISTICS, VISUAL
from oggi.plugins.rust_tables import executable


def pdf():
    stream = b"BT /F1 12 Tf 72 700 Td (Hello hello OGGI) Tj ET"
    data = b"%PDF-1.4\n"
    offsets = []
    for obj in [
        b"/Type /Catalog /Pages 2 0 R",
        b"/Type /Pages /Kids [3 0 R] /Count 1",
        b"/Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R",
        b"/Type /Font /Subtype /Type1 /BaseFont /Helvetica",
        b"/Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
    ]:
        offsets.append(len(data))
        data += (
            b"%d 0 obj\n<< " % len(offsets)
            + obj
            + (b"" if obj.endswith(b"endstream") else b" >>")
            + b"\nendobj\n"
        )
    pos = len(data)
    data += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(
        b"%010d 00000 n \n" % o for o in offsets
    )
    return data + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % pos


FILES = {
    "measure.tsv": "group\tmetric\tvalue\nA\tX\t1\nA\tX\t3\nA\tX\tNA\nB\tY\t\nC\tY\t5\n",
    "old.gff3": "c\t.\tgene\t6\t7\t.\t-\t.\tID=g3\nc\t.\tgene\t1\t1\t.\t+\t.\tID=g2\nc\t.\tgene\t2\t4\t.\t+\t.\tID=g1\n",
    "new.gff3": "c\t.\tgene\t6\t7\t.\t-\t.\tID=g3\nc\t.\tgene\t2\t5\t.\t+\t.\tID=g1\nc\t.\tgene\t8\t8\t.\t+\t.\tID=g4\n",
    "parts.gtf": 'c\t.\texon\t1\t4\t.\t+\t.\tgene_id "a"; transcript_id "t1";\nc\t.\texon\t5\t7\t.\t-\t.\tgene_id "b"; transcript_id "t2";\n',
    "m.tsv": "id\tA\tB\tC\tD\nx\t1\t2\t3\t4\ny\t0\t1\t0\t3\nz\t4\t3\t2\t1\n",
    "b.tsv": "label\tvalue\tcount\tp\nomit\t4\t5\t0.6\nkeep\t3\t2\t0.01\n",
    "xy.tsv": "x\ty\n1\t3\n2\t6\n",
    "flow.tsv": "source\ttarget\tvalue\nA\tX\t2\nA\tX\t1\nB\tY\t4\nA\tY\t1\n",
    "sets.tsv": "set\titem\nA\tx\nA\tx\nB\tx\nA\ty\nB\tz\n",
    "man.tsv": "chrom\tposition\tp\nc\t1\t0.5\nc\t4\t0.01\nd\t2\t0.8\n",
    "logo.txt": "MEME version 5\n\nALPHABET= ACGT\n\nMOTIF M1\nletter-probability matrix: alength= 4 w= 2\n0.1 0.2 0.3 0.4\n0.2 0.3 0.4 0.1\n",
    "in.fa": ">c\nACGTNACG\n>d\nGG\n",
    "stats.fa": ">c\naC*N\n>d\nGG\n",
    "prot.fa": ">example\nACDE\n",
    "dirty.txt": ">abc\na c1\ng2\n",
    "r.bed": "c\t0\t3\tone\nc\t2\t4\ttwo\nc\t7\t8\tthree\n",
    "l.tsv": "chrom\tlength\nc\t8\n",
    "a.gff3": "##gff-version 3\nc\t.\tgene\t2\t5\t.\t+\t.\tID=g1\nc\t.\texon\t2\t3\t.\t+\t.\tParent=t1\nc\t.\texon\t5\t5\t.\t+\t.\tParent=t1\n",
    "tiny.pdf": pdf(),
}
CASES = {
    "annotation-diff": "--input old.gff3 --revised new.gff3 -o changes.zip",
    "qpcr-summary": "--input measure.tsv -o summary.tsv",
    "wgdi-export": "--input old.gff3 --lengths l.tsv -o wgdi.zip",
    "split-records": "--input in.fa --annotations parts.gtf --width 4 -o parts.zip",
    "matrix-pca": "--input m.tsv --standardize -o pc.zip",
    "sample-distance": "--input m.tsv -o dist.zip",
    "pan-core-table": "--input m.tsv -o pan.tsv",
    "corrplot": "--input m.tsv -o corr.zip",
    "super-corrplot": "--input m.tsv -o super.zip",
    "correlation-matrix": "--input m.tsv -o matrices.zip",
    "bubble-filter": "--input b.tsv --max-p 0.05 --limit 1 -o bubble.svg",
    "genome-dotplot": "--input xy.tsv -o dots.svg",
    "sankey-plot": "--input flow.tsv -o flow.svg",
    "set-overlap": "--input sets.tsv -o sets.zip",
    "manhattan-plot": "--input man.tsv -o man.svg",
    "pdf-words": "--input tiny.pdf -o words.tsv",
    "genome-summary": "--input in.fa -o genome.tsv",
    "fasta-summary": "--input stats.fa -o stats.zip",
    "protein-summary": "--input prot.fa -o mass.tsv",
    "sequence-clean": "--input dirty.txt --case upper --compact --unwrap --remove-digits --strip-headers -o clean.txt",
    "bed-extract": "--input in.fa --regions r.bed -o sub.fa",
    "gene-windows": "--input a.gff3 --lengths l.tsv --width 3 --step 3 -o counts.tsv",
    "interval-annotate": "--input a.gff3 --regions r.bed -o details.tsv",
    "interval-genes": "--input a.gff3 --regions r.bed -o ids.tsv",
    "repeat-mask": "--input in.fa --regions r.bed -o mask.zip",
    "intron-gxf": "--input a.gff3 -o gaps.gff3",
}


def fixtures(root):
    for k, v in FILES.items():
        (root / k).write_bytes(v if isinstance(v, bytes) else v.encode())


class Catalog(unittest.TestCase):
    def test_contract(self):
        self.assertEqual(set(CASES), set(STATISTICS | VISUAL | RECORDS))
        cards = {t["name"]: t for g in categories.catalog() for t in g["tools"]}
        for name, line in CASES.items():
            self.assertIn(name, registry.names())
            self.assertIn("fields", cards[name])
            step = validate([{"tool": name, "args": line.split()}])[0]
            self.assertEqual(step["outputs"], [line.split()[-1]])
            self.assertEqual(
                len(step["inputs"]),
                2
                if any(
                    x in line
                    for x in ("--regions", "--lengths", "--revised", "--annotations")
                )
                else 1,
            )

    def test_bad_options(self):
        for k, opts in [
            ("gene-windows", "--step 0"),
            ("bubble-filter", "--limit -1"),
            ("matrix-pca", "-o wrong.txt"),
            ("sankey-plot", "-o out.zip"),
        ]:
            with self.assertRaises(ValueError):
                validate([{"tool": k, "args": (CASES[k] + " " + opts).split()}])


@unittest.skipUnless(executable(), "build oggi-tables first")
class Analysis(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory(prefix="样例 3 ")
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        fixtures(self.root)

    def call(self, k, line=None):
        args = command_parser(k).parse_args(shlex.split(line or CASES[k]))
        for key in ("input", "output", "lengths", "regions", "annotations", "revised"):
            if hasattr(args, key):
                setattr(args, key, str(self.root / getattr(args, key)))
        args.func(args)
        return Path(args.output)

    def test_agent(self):
        plan = validate(
            [{"tool": k, "args": line.split()} for k, line in CASES.items()]
        )
        session = SimpleNamespace(workspace=self.root, steps=[])
        for k, line in CASES.items():
            self.assertFalse(prepare(session, {"tool": k, "args": line})["issues"])
        manifest, record = execute(plan, self.root, Event(), lambda *_: None)
        self.assertEqual(record["status"], "completed", record)
        self.assertEqual(len(json.loads(manifest.read_text())["steps"]), len(CASES))
        self.assertEqual(inspect_plan(plan, self.root)["status"], "blocked")

    def test_grouped(self):
        rows = self.call("qpcr-summary").read_text().splitlines()
        self.assertEqual(rows[1].split()[:5], ["A", "X", "2", "1", "2"])
        self.assertAlmostEqual(float(rows[1].split()[5]), 2**0.5)
        self.assertEqual(rows[1].split()[6], "2")
        self.assertEqual(rows[2].split(), ["B", "Y", "0", "1", "NA", "NA", "NA"])
        self.assertEqual(rows[3].split(), ["C", "Y", "1", "0", "5", "NA", "5"])

    def test_change_report(self):
        with ZipFile(self.call("annotation-diff")) as z:
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1:],
                [b"added\t1", b"removed\t1", b"changed\t1", b"unchanged\t1"],
            )
            self.assertIn(b"g1\tchanged\tc\t2\t4\t+\tc\t2\t5\t+", z.read("changes.tsv"))

    def test_wgdi(self):
        with ZipFile(self.call("wgdi-export")) as z:
            self.assertEqual(z.read("genome.lens"), b"c\t8\t3\n")
            self.assertEqual(
                z.read("genes.gff").splitlines(),
                [
                    b"c\tg2\t1\t1\t+\t1\tg2",
                    b"c\tg1\t2\t4\t+\t2\tg1",
                    b"c\tg3\t6\t7\t-\t3\tg3",
                ],
            )

    def test_split(self):
        (self.root / "in.fa").write_text(">c details\nACG\nTNACG\n>d\nGG\n")
        with ZipFile(self.call("split-records")) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                z.read("parts.fa"), b">c.part1\nACG\nT\n>c.part2\nNACG\n>d.part1\nGG\n"
            )
            self.assertIn(b"c.part2\t.\texon\t1\t3\t.\t-", z.read("parts.gtf"))
            self.assertIn(b"c\tc.part2\t5\t8", z.read("map.tsv"))

    def test_refuse_ambiguous_inputs(self):
        for name, filename, data in [
            ("split-records", "parts.gtf", FILES["parts.gtf"].replace("5\t7", "4\t7")),
            ("split-records", "parts.gtf", FILES["parts.gtf"].replace('"b"', '"a"')),
            ("split-records", "parts.gtf", FILES["parts.gtf"].replace("5\t7", "5\t9")),
            ("annotation-diff", "new.gff3", FILES["new.gff3"] * 2),
            ("wgdi-export", "l.tsv", "chrom\tlength\nc\t6\n"),
            ("qpcr-summary", "measure.tsv", FILES["measure.tsv"].replace("NA", "NaN")),
        ]:
            with self.subTest(name=name):
                fixtures(self.root)
                (self.root / filename).write_text(data)
                with self.assertRaises(SystemExit):
                    self.call(name)
                self.assertFalse((self.root / CASES[name].split()[-1]).exists())

    def test_decimal_constant_rows_rejected_for_correlation_and_adjacency(self):
        (self.root / "m.tsv").write_text(
            "id\tA\tB\tC\nx\t0.1\t0.1\t0.1\ny\t0.2\t0.2\t0.2\n"
        )
        for name in ("correlation-matrix", "corrplot", "super-corrplot", "weighted-adjacency"):
            line = "--input m.tsv --power 2 -o net.tsv" if name == "weighted-adjacency" else CASES[name]
            with self.subTest(tool=name), self.assertRaisesRegex(SystemExit, "Constant row"):
                self.call(name, line)
            self.assertFalse((self.root / line.split()[-1]).exists())
        # Constant rows still have a well-defined Euclidean distance.
        self.assertTrue(self.call("sample-distance").exists())

    def test_numeric(self):
        from io import BytesIO
        from itertools import combinations

        import numpy as np
        from scipy.spatial.distance import cdist
        from scipy.stats import pearsonr

        a = np.array([[1, 2, 3, 4], [0, 1, 0, 3], [4, 3, 2, 1]], dtype=float)

        def read(z, name):
            return np.loadtxt(
                BytesIO(z.read(name + ".tsv")), skiprows=1, usecols=range(1, 4)
            )

        with ZipFile(self.call("matrix-pca")) as z:
            b = (a - a.mean(0)) / a.std(0, ddof=1)
            np.testing.assert_allclose(
                read(z, "scores") @ read(z, "loadings").T, b, atol=1e-10
            )
            np.testing.assert_allclose(
                np.loadtxt(BytesIO(z.read("variance.tsv")), skiprows=1, usecols=1),
                np.linalg.svd(b, compute_uv=False) ** 2 / 2,
                atol=1e-10,
            )
        with ZipFile(self.call("sample-distance")) as z:
            np.testing.assert_allclose(read(z, "distance"), cdist(a, a))
        for k in ["correlation-matrix", "corrplot", "super-corrplot"]:
            with ZipFile(self.call(k)) as z:
                for i, n in enumerate(["correlation", "pvalues"]):
                    np.testing.assert_allclose(
                        read(z, n),
                        [[pearsonr(x, y)[i] for x in a] for y in a],
                        atol=1e-10,
                    )
                if k == "super-corrplot":
                    self.assertEqual(len(z.read("pairs.tsv").splitlines()), 4)
        for n, row in enumerate(np.loadtxt(self.call("pan-core-table"), skiprows=1), 1):
            subsets = [a[:, idx] > 0 for idx in combinations(range(4), n)]
            pan, core = [
                np.mean([f(s, axis=1).sum() for s in subsets]) for f in (np.any, np.all)
            ]
            np.testing.assert_allclose(row, [n, pan, core, pan - core])

    def test_batch_pdf(self):
        line = "--input papers.zip -o all.tsv"
        for second in [b"broken", pdf().replace(b"Hello hello OGGI", b" " * 16), pdf()]:
            with ZipFile(self.root / "papers.zip", "w") as z:
                z.writestr("a.pdf", pdf())
                z.writestr("nested/b.PDF", second)
                z.writestr("ignore.txt", "ignore")
            if second == pdf():
                self.assertIn("hello\t4", self.call("pdf-words", line).read_text())
            else:
                with self.assertRaises(SystemExit):
                    self.call("pdf-words", line)
                self.assertFalse((self.root / "all.tsv").exists())

    def test_records(self):
        from Bio.SeqUtils.ProtParam import ProteinAnalysis

        p = ProteinAnalysis("ACDE")
        _, size, mass, g = (
            self.call("protein-summary").read_text().splitlines()[1].split()
        )
        self.assertEqual(int(size), 4)
        self.assertAlmostEqual(float(mass), p.molecular_weight(), places=3)
        self.assertAlmostEqual(float(g), p.gravy())
        self.assertIn("2\t10\t2\t8\t5\t8\t1\t", self.call("genome-summary").read_text())
        with ZipFile(self.call("fasta-summary")) as z:
            self.assertIn(b"2\t5\t2\t3\t2.5\t3\t1\t0.75\t0.2", z.read("summary.tsv"))
        self.assertEqual(self.call("sequence-clean").read_text().strip(), "ACG")
        self.assertEqual(
            self.call("pdf-words").read_text().splitlines(),
            ["word\tcount", "hello\t2", "oggi\t1"],
        )

    def test_intervals(self):
        self.assertEqual(
            self.call("bed-extract").read_text().splitlines()[1::2], ["ACG", "GT", "G"]
        )
        self.assertEqual(
            self.call("interval-genes").read_text().splitlines(), ["gene", "g1"]
        )
        self.assertIn("three\t\tc\t0\t.", self.call("interval-annotate").read_text())
        self.assertIn("c\t6\t8\t0\t0", self.call("gene-windows").read_text())
        self.assertIn("\tintron\t4\t4\t", self.call("intron-gxf").read_text())
        with ZipFile(self.call("repeat-mask")) as z:
            self.assertIn(b"NNNNNACN", z.read("masked.fa"))
            self.assertIn(b"c\t8\t5", z.read("summary.tsv"))

    def test_plots(self):
        for name in (
            "genome-dotplot",
            "bubble-filter",
            "sankey-plot",
            "manhattan-plot",
        ):
            data = self.call(name).read_text()
            self.assertTrue(ET.fromstring(data).tag.endswith("svg"))
            if name == "bubble-filter":
                self.assertIn("keep", data)
                self.assertNotIn("omit", data)
        for name in (
            "set-overlap",
            "sample-distance",
            "super-corrplot",
            "corrplot",
        ):
            with ZipFile(self.call(name)) as z:
                svgs = [s for s in z.namelist() if s.endswith(".svg")]
                self.assertEqual(len(svgs), 2 if name == "set-overlap" else 1)
                for f in svgs:
                    ET.fromstring(z.read(f))
                if name == "set-overlap":
                    self.assertEqual(
                        sorted(z.read("intersections.tsv").splitlines()[1:]),
                        [b"0\t1\t1", b"1\t0\t1", b"1\t1\t1"],
                    )

    def test_errors_are_atomic(self):
        for k, line in CASES.items():
            with self.subTest(tool=k):
                fixtures(self.root)
                (self.root / line.split()[1]).write_bytes(b"")
                with self.assertRaises(SystemExit):
                    self.call(k)
                self.assertEqual({p.name for p in self.root.iterdir()}, set(FILES))

    def test_malformed(self):
        for k, file, data in [
            ("bed-extract", "r.bed", "c\t0\t9\n"),
            ("gene-windows", "l.tsv", "chrom\tlength\nc\t3\n"),
            ("manhattan-plot", "man.tsv", FILES["man.tsv"].replace("0.5", "0")),
            ("corrplot", "m.tsv", FILES["m.tsv"].replace("1\t2\t3\t4", "1\t1\t1\t1")),
            ("pan-core-table", "m.tsv", FILES["m.tsv"].replace("0", "-1")),
            ("sankey-plot", "flow.tsv", FILES["flow.tsv"].replace("2", "-2")),
        ]:
            with self.subTest(tool=k):
                fixtures(self.root)
                (self.root / file).write_text(data)
                with self.assertRaises(SystemExit):
                    self.call(k)
                self.assertFalse((self.root / CASES[k].split()[-1]).exists())

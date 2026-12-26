"""Exercise all second-wave entry points using synthetic local fixtures only."""

import gzip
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
from oggi.plugins.rust_suite import WAVE2
from oggi.plugins.rust_tables import executable

FILES = {
    "plots.tsv": "group\tlabel\tvalue\tcount\tp\nA/B\tText & 中文\t2.5\t4\t0.001\nA/B\tX < Y\t-1\t1\t0.8\nA:B\tThird\t0\t2\t0\n",
    "labels.nwk": "(('A B':0.10[info],C:0.2)'inner':1e-5,'O''Neil':3)Root;\n",
    "map.tsv": "from\tto\nA B\tD E\nC\tG'X\n",
    "items.txt": "red\nblue\nred\ngreen\n",
    "payload.txt": "OGGI · 本地试点 2026\n",
    "example.fa": ">b first\nAC\nGT\n>a\nGG\n>c\nAT\n",
    "example.fq": "@b first\nAC\nGT\n+b\n!!\n@@\n@a\nGG\n+\n++\n",
    "corr.tsv": "id\tA\tB\tC\nB\t-0.8\t1\t0.3\nA\t1\t-0.8\t0.6\nC\t0.6\t0.3\t1\n",
    "p.tsv": "id\tC\tB\tA\nC\tNA\t0.4\t0.2\nA\t0.2\t0.01\t0\nB\t0.4\t0\t0.01\n",
}
CASES = {
    "go-bubble": "--input plots.tsv --title 分组结果 -o bubble.svg",
    "batch-bubble": "--input plots.tsv -o plots.zip",
    "barplot": "--input plots.tsv -o bars.svg",
    "fasta-revcomp": "--input example.fa -o reverse.fa",
    "sequence-sort": "--input example.fa --by gc -o sorted.fa",
    "fastq-to-fasta": "--input example.fq -o converted.fa",
    "fasta-sort-length": "--input example.fa --order asc -o length.fa",
    "newick-tips": "--input labels.nwk -o tips.tsv",
    "random-select": "--input items.txt --count 3 --unique --seed 42 -o picked.txt",
    "qr-code": "--input payload.txt --ecc Q -o code.png",
    "cytoscape-export": "--input corr.tsv --pvalues p.tsv --min-abs 0.5 --max-p 0.05 -o network.zip",
}


def fixtures(root):
    for filename, text in FILES.items():
        (root / filename).write_text(text, encoding="utf8")


class Contract(unittest.TestCase):
    def test_catalog_and_inputs(self):
        self.assertEqual(set(WAVE2), set(CASES))
        cards = {t["name"]: t for g in categories.catalog() for t in g["tools"]}
        for name, line in CASES.items():
            self.assertIn(name, registry.names())
            self.assertIn("--input", registry.describe(name))
            self.assertIn("fields", cards[name])
            step = validate([{"tool": name, "args": shlex.split(line)}])[0]
            self.assertEqual(step["outputs"], [line.split()[-1]])
            self.assertEqual(
                len(step["inputs"]), 2 if name == "cytoscape-export" else 1
            )

    def test_preflight_rejects_invalid_options(self):
        for name, extra in [
            ("random-select", "--count 0"),
            ("random-select", "--seed -1"),
            ("qr-code", "--scale 100"),
            ("go-bubble", "-o wrong.png"),
            ("cytoscape-export", "--max-p nan"),
            ("fasta-revcomp", "--threads 0"),
        ]:
            with self.subTest(name=name, extra=extra), self.assertRaises(ValueError):
                validate([{"tool": name, "args": (CASES[name] + " " + extra).split()}])


@unittest.skipUnless(executable(), "build oggi-tables first")
class Native(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="工具 test ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def call(self, name, line=None):
        args = command_parser(name).parse_args(shlex.split(line or CASES[name]))
        for key in ("input", "output", "mapping", "pvalues"):
            if hasattr(args, key):
                setattr(args, key, str(self.root / getattr(args, key)))
        args.func(args)
        return Path(args.output)

    def test_plots(self):
        tree = ET.parse(self.call("go-bubble"))
        self.assertIn("Text & 中文", "".join(tree.getroot().itertext()))
        circles = tree.findall(".//{*}g/{*}g/{*}circle")
        self.assertEqual([float(x.attrib["r"]) for x in circles[:2]], [17, 8.5])
        bars = ET.parse(self.call("barplot")).findall(".//{*}g/{*}g/{*}rect")
        self.assertEqual(len(bars), 3)
        self.assertNotEqual(bars[0].get("fill"), bars[1].get("fill"))
        with ZipFile(self.call("batch-bubble")) as z:
            self.assertEqual(z.namelist(), ["plot-0001.svg", "plot-0002.svg", "index.tsv"])
            self.assertIn("A/B\tplot-0001.svg\t2", z.read("index.tsv").decode())
            for item in z.namelist()[:2]:
                ET.fromstring(z.read(item))

    def test_network(self):
        with ZipFile(self.call("cytoscape-export")) as z:
            self.assertEqual(z.read("nodes.tsv"), b"id\nA\nB\nC\n")
            self.assertEqual(
                z.read("edges.tsv"), b"source\ttarget\tcorrelation\tp_value\nA\tB\t-0.8\t0.01\n"
            )

    def test_newick(self):
        self.assertEqual(self.call("newick-tips").read_text(), "order\tlabel\n1\tA B\n2\tC\n3\tO'Neil\n")

    def test_duplicates_and_escaped_newick(self):
        (self.root / "labels.nwk").write_text("[X](a,a,'a,b')95;")
        self.assertEqual(self.call("newick-tips").read_text(), "order\tlabel\n1\ta\n2\ta\n3\ta,b\n")

    def test_sample(self):
        x = self.call("random-select").read_text()
        self.assertEqual(set(x.splitlines()), {"red", "blue", "green"})
        self.assertEqual(
            x, self.call("random-select", CASES["random-select"].replace("picked", "again")).read_text()
        )
        self.assertEqual(
            len(
                self.call("random-select", "--input items.txt --replace --count 6 -o many.txt")
                .read_text()
                .splitlines()
            ),
            6,
        )

    def test_qr(self):
        svg = ET.parse(self.call("qr-code", "--input payload.txt -o test.svg")).getroot()
        self.assertTrue(svg.tag.endswith("svg"))
        self.assertTrue(self.call("qr-code").read_bytes().startswith(b"\x89PNG"))

    def test_qr_decode(self):
        try:
            import zxingcpp
            from PIL import Image
        except ImportError:
            self.skipTest("Independent decoder requires zxing-cpp and Pillow")
        with Image.open(self.call("qr-code")) as im:
            self.assertEqual(zxingcpp.read_barcode(im).text, FILES["payload.txt"].rstrip())

    def test_record_conversions(self):
        self.assertEqual(self.call("fastq-to-fasta").read_text(), ">b first\nACGT\n>a\nGG\n")
        self.assertEqual(self.call("fasta-revcomp").read_text(), ">b first\nACGT\n>a\nCC\n>c\nAT\n")
        self.assertEqual(self.call("sequence-sort").read_text(), ">a\nGG\n>b first\nACGT\n>c\nAT\n")
        self.assertEqual(self.call("fasta-sort-length").read_text(), ">a\nGG\n>c\nAT\n>b first\nACGT\n")

    def test_gzip_rna(self):
        (self.root / "in.gz").write_bytes(gzip.compress(b">r\naURykmN-\n"))
        self.assertEqual(
            self.call("fasta-revcomp", "--input in.gz --alphabet rna -o r.fa").read_text(),
            ">r\n-NkmrYAu\n",
        )

    def test_invalid_inputs_never_publish(self):
        for name, filename, s in [
            ("go-bubble", "plots.tsv", FILES["plots.tsv"].replace("0.001", "1.1")),
            ("barplot", "plots.tsv", FILES["plots.tsv"].replace("2.5", "NaN")),
            ("batch-bubble", "plots.tsv", "group\tvalue\n"),
            ("cytoscape-export", "p.tsv", FILES["p.tsv"].replace("0.4", "0.1", 1)),
            ("newick-tips", "labels.nwk", "(x,,y);"),
            ("fasta-revcomp", "example.fa", ">bad\n?\n"),
            ("fastq-to-fasta", "example.fq", "@a\nabc\n+\n!\n"),
            ("sequence-sort", "example.fa", ">bad\nNNN\n"),
            ("fasta-sort-length", "example.fa", ">bad\n"),
            ("random-select", "items.txt", "only\n"),
            ("qr-code", "payload.txt", ""),
        ]:
            with self.subTest(tool=name):
                fixtures(self.root)
                (self.root / filename).write_text(s, encoding="utf8")
                with self.assertRaises(SystemExit):
                    self.call(name)
                self.assertEqual({p.name for p in self.root.iterdir()}, set(FILES))

    def test_full_agent_run(self):
        plan = validate([{"tool": name, "args": shlex.split(line)} for name, line in CASES.items()])
        session = SimpleNamespace(workspace=self.root, steps=[])
        for name, line in CASES.items():
            self.assertFalse(prepare(session, {"tool": name, "args": line})["issues"])
        manifest, record = execute(plan, self.root, Event(), lambda *_: None)
        self.assertEqual(record["status"], "completed", record)
        self.assertEqual(len(json.loads(manifest.read_text())["steps"]), len(CASES))
        self.assertEqual(inspect_plan(plan, self.root)["status"], "blocked")

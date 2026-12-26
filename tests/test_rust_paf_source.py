"""Graph selections preserve PAF provenance, including discarded rows."""
import gzip
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from oggi import command_parser

DATA = ("# header\nq\t6\t0\t1\t+\tt\t6\t0\t1\t1\t1\t0\tZZ:Z:private-a\n\n"
        "q\t6\t1\t3\t-\tt\t6\t1\t3\t2\t2\t42\tcs:Z::2\tZZ:Z:private-b\n")
ALLOW = "--allow-unverified-tags"


def cli(name, *args):
    parsed = command_parser(name).parse_args(list(map(str, args)))
    parsed.func(parsed)


class Source(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "data.paf"
        self.graph = self.root / "graph.zip"
        self.out = self.root / "review.zip"
        self.src.write_text(DATA)
        q, t = self.root / "q.gfa", self.root / "t.gfa"
        q.write_text("S\tq\t*\tLN:i:6\n")
        t.write_text("S\tt\t*\tLN:i:6\n")
        cli("gfa-view", "--input", q, "--reference", t, "--alignments", self.src,
            "--min-mapq", "1", "-o", self.graph)
        with ZipFile(self.graph) as z:
            self.files = {k:z.read(k) for k in z.namelist()}

    def report(self, *options):
        self.out.unlink(missing_ok=True)
        cli("paf-differences", "--input", self.src, "--report", "--graph-report",
            self.graph, *options, "-o", self.out)
        with ZipFile(self.out) as z:
            return {k:z.read(k) for k in z.namelist()}

    def rewrite(self):
        with ZipFile(self.graph, "w") as z:
            for k, v in self.files.items():
                z.writestr(k, v)

    def test_hash(self):
        h = hashlib.sha256()
        for i,line in enumerate(DATA.splitlines(),1):
            if line and not line.startswith("#"):
                h.update(i.to_bytes(8,"big")+line.encode()+b"\n")
        self.assertEqual(json.loads(self.files["paf-source.json"])["sha256"],h.hexdigest())
        result = self.report()
        self.assertIn(b"matched\t2",result["source-check.tsv"])
        self.assertTrue(all(b"private-" not in x for x in [*result.values(), *self.files.values()]))

    def test_line_endings(self):
        self.src = self.root / "copy.paf.gz"
        self.src.write_bytes(gzip.compress(DATA.replace("# header","# comment").rstrip().replace("\n","\r\n").encode()))
        self.assertIn(b"matched",self.report()["source-check.tsv"])

    def test_tags(self):
        for name in ("private-a","private-b","\tcs:Z::2"):
            self.src.write_text(DATA.replace(name,""))
            with self.assertRaisesRegex(SystemExit,"digest does not match"):
                self.report()
            self.assertFalse(self.out.exists())
            self.assertIn(b"changed",self.report(ALLOW)["source-check.tsv"])

    def test_legacy(self):
        del self.files["paf-source.json"]
        self.rewrite()
        with self.assertRaisesRegex(SystemExit,"Legacy graph"):
            self.report()
        self.assertIn(b' data-status="legacy"',self.report(ALLOW)["index.html"])

    def test_filter_status(self):
        self.files["alignment-audit.tsv"] = self.files["alignment-audit.tsv"].replace(b"\tmapq\n", b"\tkept\n")
        self.rewrite()
        with self.assertRaisesRegex(SystemExit,"disagrees"):
            self.report(ALLOW)

    def test_metadata(self):
        for key,value in [("version",2),("records",1),("min_mapq",255),("min_identity","NaN"),("sha256","x")]:
            md = json.loads(self.files["paf-source.json"])
            saved = self.files["paf-source.json"]
            md[key] = value
            self.files["paf-source.json"] = json.dumps(md)
            self.rewrite()
            with self.assertRaises(SystemExit):
                self.report(ALLOW)
            self.files["paf-source.json"] = saved

    def test_changed_column(self):
        self.src.write_text(DATA.replace("42","41"))
        with self.assertRaisesRegex(SystemExit,"does not match"):
            self.report(ALLOW)

    def test_orphan_option(self):
        with self.assertRaisesRegex(SystemExit,"requires"):
            cli("paf-differences","--input",self.src,"--report",ALLOW,"-o",self.out)

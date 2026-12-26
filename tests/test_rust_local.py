"""Local utilities. No network, external services or real study data."""

import csv
import json
import shlex
import struct
import subprocess
import unittest
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile

from oggi import command_parser
from oggi.agents.agents.desktop_workflow import prepare
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import LOCAL
from oggi.plugins.rust_tables import executable

CASES = {
    "form-builder": "--input flags.tsv --program example -o form.html",
    "web-directory": "--input links.tsv -o links.html",
    "pubmed-summary": "--input records.csv -o literature.zip",
    "rolling-draw": "--input names.txt -o draw.html",
    "local-dictionary": "--input terms.tsv -o dict.html",
    "random-player": "--input title.txt -o music.html",
    "draw-overlay": "--input image.png -o annotate.html",
    "bed-intersect": "--input left.bed --regions right.bed --unmatched -o intersect.tsv",
    "set-enrichment": "--input sets.tsv --universe all.txt --selected selected.txt -o enrichment.tsv",
}
FILES = {
    "flags.tsv": "flag\tlabel\tdefault\n--size\tSize\t3\n--title\tTitle\tA & B\n",
    "links.tsv": "title\turl\nOGGI\thttps://example.org/oggi\nDocs\thttps://example.org/docs\n",
    "records.csv": 'PMID,Title,Journal,Publication Year\n1,"One, two",Journal A,2020\n1,Duplicate,Journal A,2020\n2,Three,Journal B,2020\n',
    "names.txt": "Alice\nBob\nAlice\n",
    "terms.tsv": "term\tdefinition\nalpha\t第一项\nbeta\t第二项\nbeta\t另一个含义\n",
    "title.txt": "本地歌单\n",
    "left.bed": "c\t0\t4\tOne\nc\t4\t6\tTwo\nd\t1\t3\tThree\n",
    "right.bed": "c\t3\t4\tX\nc\t2\t6\tY\n",
    "sets.tsv": "term\titem\nX\ta\nX\tb\nX\ta\nY\tc\nY\td\n",
    "all.txt": "a\nb\nc\nd\ne\n",
    "selected.txt": "a\nb\n",
}


def fixtures(root):
    for file, data in FILES.items():
        (root / file).write_text(data)
    with ZipFile(root / "reports.zip", "w") as z:
        z.writestr(
            "a/summary.txt", "PASS\tBasic Statistics\ta.fastq\nWARN\tOther\ta.fastq\n"
        )
        z.writestr("b/summary.txt", "FAIL\tBasic Statistics\tb.fastq\n")
        z.writestr("notes.md", "Example")

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data))
        )

    px = (b"\0" + b"\xf5\xf8\xed" * 640) * 360
    (root / "image.png").write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 640, 360, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(px))
        + chunk(b"IEND", b"")
    )


@unittest.skipUnless(executable(), "build oggi-tables first")
class LocalTools(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="本地 6 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def call(self, k, *extra):
        args = command_parser(k).parse_args(shlex.split(CASES[k]) + list(extra))
        for key in ("input", "output", "universe", "selected", "regions"):
            if hasattr(args, key):
                setattr(args, key, str(self.root / getattr(args, key)))
        args.func(args)
        return Path(args.output)

    def lookup(self, word):
        data = subprocess.check_output(
            [
                str(executable()),
                "dictionary-search",
                str(self.root / "terms.tsv"),
                word,
            ],
            stderr=subprocess.PIPE,
        )
        return json.loads(data)

    def test_dictionary_order(self):
        (self.root / "terms.tsv").write_text(
            "definition\tterm\nAlpha\tx\nB\tpreALPHA\nC\tAlphabet\nD\talpha\nE\tAlpha\n"
        )
        result = self.lookup("  ALPHA ")
        self.assertEqual(result["total"], 5)
        self.assertEqual(
            [r[1] for r in result["matches"]], ["D", "E", "C", "B", "Alpha"]
        )

    def test_dictionary_preview(self):
        (self.root / "terms.tsv").write_text(
            "term\tdefinition\n" + "prefix\t多义\n" * 50 + "pre\t末行\n"
        )
        self.assertEqual(self.lookup("多义")["total"], 50)
        result = self.lookup("pre")
        self.assertEqual(len(result["matches"]), 30)
        self.assertEqual(result["matches"][0], ["pre", "末行"])
        self.assertEqual(self.lookup("absent"), {"matches": [], "total": 0})

    def test_dictionary_invalid(self):
        for query in [" ", "x" * 201, "x\ny"]:
            with self.assertRaises(subprocess.CalledProcessError):
                self.lookup(query)
        for data in [
            "term\tdefinition\n",
            "term\tterm\nA\tB\n",
            "term\tdefinition\nx\t\n",
        ]:
            (self.root / "terms.tsv").write_text(data)
            with self.assertRaises(subprocess.CalledProcessError):
                self.lookup("x")

    def test_desktop_form(self):
        import json

        text = "flag\tlabel\tdefault\ttype\trequired\toptions\n--fmt\t格式\tcsv\tchoice\ttrue\tcsv|tsv\n\t路径\tA & B\tfile\tfalse\t\n"
        (self.root / "flags.tsv").write_text(text)
        with ZipFile(self.call("form-builder", "--desktop", "-o", "app.zip")) as z:
            spec = json.loads(z.read("form.json"))
            self.assertEqual(spec["program"], "example")
            self.assertEqual(spec["fields"][0]["options"], ["csv", "tsv"])
            self.assertEqual(spec["fields"][1]["default"], "A & B")
            self.assertNotIn(b"A & B", z.read("launch.py"))
            compile(z.read("launch.py"), "launch.py", "exec")

    def test_desktop_bad_fields(self):
        for row in (
            "--x\tA\tbad\tinteger\tfalse\t",
            "--a\tA\ta\tchoice\tfalse\tb|c",
            "\tX\ttrue\tswitch\tfalse\t",
            "--x\tA\t\tunknown\ttrue\t",
            "--x\tA\t\ttext\tmaybe\t",
        ):
            (self.root / "flags.tsv").write_text(
                "flag\tlabel\tdefault\ttype\trequired\toptions\n" + row + "\n"
            )
            with self.subTest(row=row), self.assertRaises(SystemExit):
                self.call("form-builder", "--desktop", "-o", "bad.zip")
            self.assertFalse((self.root / "bad.zip").exists())

    def test_desktop_legacy_columns(self):
        with ZipFile(self.call("form-builder", "--desktop", "-o", "legacy.zip")) as z:
            self.assertIn(b"--size", z.read("form.json"))
        with self.assertRaises((ValueError, SystemExit)):
            self.call("form-builder", "--desktop")

    def enrichment_zip(self, kind, content):
        (self.root / "sets.tsv").write_text(content)
        return ZipFile(
            self.call(
                "set-enrichment", "--annotation", kind, "--report", "-o", "report.zip"
            )
        )

    def test_enrichment_gaf(self):
        def line(item, rel="involved_in", code="IEA"):
            return (
                f"Demo\t{item}\t{item}\t{rel}\tGO:0000001\tref:1\t{code}\t\tP\t\t\tprotein\ttaxon:1\t20250101\tDemo\t\t"
                + "\n"
            )

        with self.enrichment_zip(
            "gaf",
            "!gaf-version: 2.2\n"
            + line("a") * 2
            + line("b", "NOT|involved_in")
            + line("c", code="ND")
            + line("outside"),
        ) as z:
            self.assertEqual(
                z.read("audit.tsv").decode().splitlines()[1],
                "gaf\t5\t2\t1\t1\t1\t2\t1\t1",
            )
            self.assertIn(b"b\ttrue", z.read("unmatched.tsv"))
            self.assertIn(b"GO:0000001\tP\ta\ttrue", z.read("members.tsv"))

    def test_enrichment_kegg(self):
        (self.root / "all.txt").write_text("test:a\ntest:b\ntest:c\n")
        (self.root / "selected.txt").write_text("test:b\n")
        with self.enrichment_zip(
            "kegg", "path:test10000\ttest:a\ntest:b\tpath:test10000\n"
        ) as z:
            self.assertIn(b"path:test10000\t3\t1\t2\t1", z.read("enrichment.tsv"))

    def test_enrichment_gmt(self):
        with self.enrichment_zip(
            "gmt", "X\t</script><img>\ta\tb\ta\nY\tother\tc\td\n"
        ) as z:
            self.assertNotIn(b"</script><img>", z.read("index.html"))
            self.assertIn(b"X\t5\t2\t2\t2", z.read("enrichment.tsv"))
            self.assertIn(b"Y\t5\t2\t2\t0\t1\t1", z.read("enrichment.tsv"))

    def test_enrichment_invalid(self):
        for kind, line in [
            ("kegg", "path:a\tpath:b"),
            ("gmt", "X\ttitle"),
            ("gaf", "!gaf-version: 2.1\n"),
            ("gaf", "!gaf-version: 2.2\nbroken"),
        ]:
            with self.subTest(kind=kind, line=line), self.assertRaises(SystemExit):
                self.enrichment_zip(kind, line)
            self.assertFalse((self.root / "report.zip").exists())
        with self.assertRaises((SystemExit, ValueError)):
            self.call("set-enrichment", "--report")

    def test_agent(self):
        self.assertEqual(set(LOCAL), set(CASES))
        plan = validate([{"tool": k, "args": s.split()} for k, s in CASES.items()])
        session = SimpleNamespace(workspace=self.root, steps=[])
        for k, line in CASES.items():
            self.assertFalse(prepare(session, {"tool": k, "args": line})["issues"])
        record = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(record["status"], "completed", record)

    def test_tables(self):
        from scipy.stats import hypergeom

        with self.call("set-enrichment").open() as f:
            x, y = list(csv.DictReader(f, delimiter="\t"))
            self.assertAlmostEqual(float(x["p"]), hypergeom.sf(1, 5, 2, 2))
            self.assertAlmostEqual(float(x["p_bh"]), 0.2)
            self.assertEqual(y["p"], "1")
        self.assertEqual(
            self.call("bed-intersect").read_text().splitlines()[1:],
            [
                "c\t2\t4\tOne\tY\t2",
                "c\t3\t4\tOne\tX\t1",
                "c\t4\t6\tTwo\tY\t2",
                "d\t1\t3\tThree\t\t0",
            ],
        )

    def test_reports(self):
        with ZipFile(self.call("pubmed-summary")) as z:
            self.assertIn(b"2020\t2", z.read("years.tsv"))
            self.assertNotIn(b"Duplicate", z.read("articles.tsv"))
    def test_bookmark_defaults(self):
        (self.root / "links.tsv").write_text("title\turl\nMine\thttps://arxiv.org\n")
        html = self.call("web-directory", "--starter").read_text()
        self.assertEqual(html.count("<article>"), 10)
        self.assertIn("Mine ↗", html)
        self.assertIn("bookmarks.tsv", html)

    def test_online_modes(self):
        self.assertNotIn("youdao.com", self.call("local-dictionary").read_text())
        (self.root / "dict.html").unlink()
        self.assertIn(
            "dict.youdao.com/result",
            self.call("local-dictionary", "--youdao").read_text(),
        )
    def test_music_local_offline(self):
        page = self.call("random-player").read_text()
        self.assertNotIn("music.163.com", page)
        self.assertNotIn("frame-src", page)
        self.assertIn("本地歌单", page)

    def test_screen_overlay_resource(self):
        import subprocess

        page = subprocess.check_output([str(executable()), "screen-overlay"], text=True)
        self.assertIn("canvas.toBlob", page)
        self.assertNotIn("getDisplayMedia", page)
        self.assertIn("default-src 'none'", page)

    def test_safe_pages(self):
        (self.root / "terms.tsv").write_text(
            "term\tdefinition\nx\t</script><script>bad()</script>\n"
        )
        for k, line in CASES.items():
            if line.endswith(".html"):
                data = self.call(k).read_text()
                self.assertIn("Content-Security-Policy", data)
                self.assertEqual(data.count("</script>"), 1)
                self.assertNotIn("<script>bad()", data)
                if k == "rolling-draw":
                    self.assertEqual(data.count("<option>"), 2)

    def test_invalid(self):
        for k, name, s in [
            ("web-directory", "links.tsv", "title\turl\nx\tjavascript:alert(1)\n"),
            (
                "form-builder",
                "flags.tsv",
                FILES["flags.tsv"].replace("--title", "--size"),
            ),
            ("set-enrichment", "selected.txt", "unknown\n"),
            ("draw-overlay", "image.png", "oops"),
        ]:
            with self.subTest(k=k):
                fixtures(self.root)
                (self.root / name).write_text(s)
                with self.assertRaises(SystemExit):
                    self.call(k)
                self.assertFalse((self.root / CASES[k].split()[-1]).exists())

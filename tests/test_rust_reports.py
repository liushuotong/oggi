"""Synthetic data for matrix summaries, alignment by ID and SVG plots."""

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
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import REPORTS
from oggi.plugins.rust_tables import executable

CASES = {
    "cell-counts": "--input matrix.tsv -o cells.tsv",
    "weighted-adjacency": "--input matrix.tsv --power 2 --signed -o net.tsv",
    "contrast-summary": "--input results.tsv -o counts.tsv",
    "volcano-plot": "--input results.tsv --effect 1.5 --max-p 0.05 -o volcano.svg",
    "ranked-sets": "--input ranks.tsv --sets sets.tsv -o scores.tsv",
    "interval-view": "--input demo.bed -o intervals.svg",
    "tree-diagram": "--input tree.nwk -o tree.svg",
    "block-ribbons": "--input blocks.tsv -o blocks.svg",
}
FILES = {
    "matrix.tsv": "id\tA\tB\tC\nx\t1\t2\t3\ny\t3\t2\t1\nz\t1\t0\t1\n",
    "results.tsv": "contrast\tid\tlog2FoldChange\tpadj\nX\ta\t-2\t0.01\nX\tb\t0.3\t0.4\nX\tc\t3\t0\nX\td\tNA\tNA\n",
    "ranks.tsv": "item\tscore\nb\t1\nc\t-2\na\t3\nd\t-3\n",
    "sets.tsv": "term\titem\nUp\ta\nUp\tb\nDown\tc\nDown\td\n",
    "demo.bed": "c\t1\t4\tA\nc\t2\t7\tB\nd\t5\t9\tC\n",
    "tree.nwk": "(('A & B':1,C:2)N,D[tip],E);",
    "blocks.tsv": "start1\tend1\tstart2\tend2\n1\t10\t2\t17\n12\t20\t29\t20\n",
}


def fixtures(root):
    for key, data in FILES.items():
        (root / key).write_text(data)
    with ZipFile(root / "samples.zip", "w") as z:
        z.writestr("S1/abundance.tsv", "target_id\ttpm\test_counts\nx\t1\t3\ny\t2\t1\n")
        z.writestr("S2/abundance.tsv", "target_id\ttpm\test_counts\ny\t4\t3\nx\t5\t4\n")


@unittest.skipUnless(executable(), "build oggi-tables first")
class Reports(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="报告 7 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def call(self, k):
        args = command_parser(k).parse_args(CASES[k].split())
        for key in ("input", "output", "sets"):
            if hasattr(args, key):
                setattr(args, key, str(self.root / getattr(args, key)))
        args.func(args)
        return Path(args.output).read_text()

    def explorer(self, tool, content):
        import json

        (self.root / "results.tsv").write_text(content)
        args = command_parser(tool).parse_args(
            [
                "--input",
                str(self.root / "results.tsv"),
                "--interactive",
                "--output",
                str(self.root / "report.html"),
            ]
        )
        args.func(args)
        html = Path(args.output).read_text()
        self.assertNotIn("</script><img", html)
        return json.loads(html.split('id="data">')[1].split("</script>")[0])

    def compare(self, data, *opts):
        path = self.root / "results.tsv"
        path.write_text(data)
        target = self.root / "compare.zip"
        args = command_parser("volcano-plot").parse_args(
            [
                "--input",
                str(path),
                "--compare",
                "--effect",
                "1",
                "--max-p",
                "0.05",
                "-o",
                str(target),
                *opts,
            ]
        )
        args.func(args)
        return ZipFile(target)

    def test_compare_directions(self):
        data = "contrast\tid\tlog2FoldChange\tpadj\n"
        for i, (a, b) in enumerate(
            [(1, 1), (-1, 1), (2, 0), (0, -1), (0, 0), ("NA", 1), (1, None)]
        ):
            data += f"L\t{i}\t{a}\t0.05\n"
            if b is not None:
                data += f"R\t{i}\t{b}\t0\n"
        with self.compare(data) as z:
            self.assertEqual(
                z.read("pairs.tsv").splitlines()[1], b"L\tR\t5\t2\t1\t1\t1\t1\t1\t0.5"
            )
            self.assertIn(b"5\tmissing\tup", z.read("states.tsv"))
            self.assertIn(b"6\tup\tabsent", z.read("states.tsv"))
            self.assertIn(b"U-\t1", z.read("patterns.tsv"))
            self.assertIn(b"R\t3\t1\t2\t0\t1", z.read("groups.tsv"))

    def test_compare_empty_union(self):
        with self.compare(
            "contrast\tid\tlog2FoldChange\tpadj\nA\tx\t0\t0\nB\tx\t0\t0\n"
        ) as z:
            self.assertEqual(
                z.read("pairs.tsv").splitlines()[1], b"A\tB\t1\t0\t0\t0\t0\t0\t1\t"
            )

    def test_compare_untrusted_labels(self):
        with self.compare(
            "contrast\tid\tlog2FoldChange\tpadj\nA\t</script><img>\tNA\tNA\n</script>\t0001\t2\t0\n"
        ) as z:
            for key in ["index.html", "volcano.html"]:
                self.assertNotIn(b"</script><img>", z.read(key))
            self.assertIn(b"0001\tup\tabsent", z.read("states.tsv"))

    def test_compare_invalid(self):
        data = FILES["results.tsv"]
        for body, opts in [
            (data, []),
            (data.replace("contrast", "other"), []),
            (data + "Y\ta\t1\t2\n", []),
            (data + "Y\ta\t1\t0\n", ["--interactive"]),
            (data + "".join(f"{i}\ta\t1\t0\n" for i in range(40)), []),
        ]:
            with self.assertRaises(SystemExit):
                self.compare(body, *opts)
            self.assertFalse((self.root / "compare.zip").exists())

    def test_explorer_multiple_groups(self):
        example = (
            FILES["results.tsv"]
            + "Y\ta\t-1\t0.05\nY\tb\t1\t0.05\nY\tc\t0\t0\nY\t</script><img>\tNA\t1\n"
        )
        alpha, effect, groups, records = self.explorer("volcano-plot", example)
        self.assertEqual((alpha, effect), (0.05, 1))
        self.assertEqual(groups, {"X": [1, 1, 1, 1], "Y": [1, 1, 1, 1]})
        self.assertEqual(records[-1], ["Y", "</script><img>", None, 1])

    def test_explorer_no_contrast(self):
        self.assertEqual(
            self.explorer("volcano-plot", "id\tlog2FoldChange\tpadj\na\tNA\tNA\n")[2],
            {"all": [0, 0, 0, 1]},
        )

    def test_explorer_missing_partner(self):
        with self.assertRaises(SystemExit):
            self.explorer(
                "contrast-summary", FILES["results.tsv"].replace("NA\tNA", "NA\t1.5")
            )

    def test_explorer_duplicate(self):
        with self.assertRaises(SystemExit):
            self.explorer("contrast-summary", FILES["results.tsv"] + "X\ta\t0\t0\n")

    def test_agent(self):
        self.assertEqual(set(REPORTS), set(CASES))
        plan = validate([{"tool": k, "args": s.split()} for k, s in CASES.items()])
        session = SimpleNamespace(workspace=self.root, steps=[])
        for k, line in CASES.items():
            self.assertFalse(prepare(session, {"tool": k, "args": line})["issues"])
        record = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(record["status"], "completed", record)

    def modules(self, content, extra=""):
        (self.root / "net.tsv").write_text(content)
        args = command_parser("weighted-adjacency").parse_args(
            [
                "--input",
                str(self.root / "net.tsv"),
                "--output",
                str(self.root / "out.zip"),
                "--modules",
                *extra.split(),
            ]
        )
        args.func(args)
        return ZipFile(args.output)

    def test_auto_power_fallback(self):
        with self.modules(
            "id\ta\tb\tc\nx\t1\t2\t3\ny\t3\t2\t1\n", "--auto-power --power 4"
        ) as z:
            self.assertIn("无候选达标", z.read("settings.tsv").decode())
            rows = z.read("powers.tsv").decode().splitlines()
            self.assertEqual(len(rows), 16)
            self.assertTrue(all(r.split("\t")[1:3] == ["NA", "NA"] for r in rows[1:]))

    def test_auto_power_chosen(self):
        with self.modules(
            "id\ta\tb\tc\td\nx\t1\t2\t3\t5\ny\t2\t4\t6\t8\nz\t4\t3\t2\t1\nw\t8\t6\t4\t2\n",
            "--signed --auto-power --fit-cutoff 0",
        ) as z:
            self.assertTrue(
                z.read("settings.tsv").decode().splitlines()[1].startswith("1\t自动\t")
            )
            self.assertEqual(z.read("powers.tsv").count(b"true"), 1)
            self.assertIn("幂 1（自动）", z.read("index.html").decode())

    def test_dynamic_contract(self):
        from unittest.mock import patch

        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            for opts in [
                "--dynamic",
                "--dynamic --cut-height 0.4",
                "--deep-split 1",
                "--dynamic --deep-split 5",
                "--fit-cutoff 0.5",
                "--auto-power --fit-cutoff nan",
            ]:
                with self.assertRaises(SystemExit):
                    self.modules("id\ta\tb\tc\nx\t1\t2\t3\ny\t3\t2\t1\n", opts)
                self.assertFalse((self.root / "out.zip").exists())

    def test_seurat_contract(self):
        from oggi.plugins.rust_suite import options

        parser = command_parser("cell-counts")
        for flags in [
            "--seurat --resolution nan",
            "--seurat --pcs 1",
            "--seurat --min-features 0",
            "--pcs 2",
            "--resolution 1",
            "",
        ]:
            with self.assertRaises(ValueError):
                options(
                    parser.parse_args(
                        ["--input", "m.tsv", "-o", "result.zip", *flags.split()]
                    )
                )
        with self.assertRaises(ValueError):
            options(
                parser.parse_args(["--input", "m.tsv", "-o", "result.tsv", "--seurat"])
            )

    def test_seurat_missing_backend(self):
        from unittest.mock import patch

        from oggi.plugins.rust_suite import check_programs

        args = command_parser("cell-counts").parse_args(
            ["--input", "m.tsv", "--seurat", "-o", "output.zip"]
        )
        with (
            patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
            patch("oggi.plugins.rust_suite.Path.home", return_value=self.root),
            self.assertRaisesRegex(ValueError, "Seurat"),
        ):
            check_programs(args)

    def test_seurat_filter_before_backend(self):
        from unittest.mock import patch

        args = command_parser("cell-counts").parse_args(
            [
                "--input",
                str(self.root / "m.tsv"),
                "--seurat",
                "--min-features",
                "3",
                "-o",
                str(self.root / "out.zip"),
            ]
        )
        with patch(
            "oggi.plugins.rust_suite.check_programs",
            return_value={"rscript": "/not/a/real/runtime"},
        ):
            for value in ["0", "-1", "0.5"]:
                data = "id\t" + "\t".join(f"c{i}" for i in range(30)) + "\n"
                (self.root / "m.tsv").write_text(
                    data
                    + "".join(f"r{i}" + ("\t" + value) * 30 + "\n" for i in range(60))
                )
                with self.assertRaises(SystemExit) as err:
                    args.func(args)
                self.assertRegex(
                    str(err.exception), "retained columns|nonnegative integers"
                )
                self.assertFalse((self.root / "out.zip").exists())

    def test_static_modules(self):
        from io import StringIO

        import numpy as np

        with self.modules(
            "id\ta\tb\tc\td\nx\t1\t2\t3\t4\ny\t2\t4\t6\t8\nz\t4\t3\t2\t1\nw\t8\t6\t4\t2\n",
            "--signed --power 2",
        ) as z:
            self.assertEqual(len(z.namelist()), 7)
            m = np.loadtxt(
                StringIO(z.read("tom.tsv").decode()), skiprows=1, usecols=(1, 2, 3, 4)
            )
            np.testing.assert_allclose(
                m, np.kron(np.eye(2), np.ones((2, 2))), atol=1e-12
            )
            self.assertEqual(
                [
                    r.split("\t")[1]
                    for r in z.read("members.tsv").decode().splitlines()[1:]
                ],
                ["M001", "M001", "M002", "M002"],
            )
            scores = np.loadtxt(
                StringIO(z.read("eigengenes.tsv").decode()), skiprows=1, usecols=(1, 2)
            )
            np.testing.assert_allclose(
                scores[:, 0], np.array([-3, -1, 1, 3]) / np.sqrt(20)
            )
            np.testing.assert_allclose(scores[:, 1], -scores[:, 0])
            self.assertIn(b"Content-Security-Policy", z.read("index.html"))

    def test_unsigned_module(self):
        with self.modules("id\ta\tb\tc\nx\t1\t2\t3\ny\t3\t2\t1\n") as z:
            self.assertIn(b"M001\t2\t", z.read("modules.tsv"))
            self.assertEqual(len(z.read("merges.tsv").splitlines()), 2)

    def test_modules_empty(self):
        with self.modules(
            "id\ta\tb\tc\n</script>\t1\t2\t3\ny\t3\t2\t1\n", "--signed"
        ) as z:
            self.assertEqual(z.read("members.tsv").count(b"unassigned"), 2)
            self.assertEqual(z.read("eigengenes.tsv"), b"sample\na\nb\nc\n")
            self.assertIn(b"&lt;/script&gt;", z.read("index.html"))

    def test_invalid_modules(self):
        base = "id\ta\tb\tc\nx\t1\t2\t3\ny\t3\t2\t1\n"
        for text, opts in [
            (base, "--min-size 1"),
            (base, "--cut-height nan"),
            (base, "--cut-height 1.1"),
            (base + "z\t1\t1\t1\n", ""),
            (base + "".join(f"k{i}\t1\t2\t3\n" for i in range(499)), ""),
        ]:
            with self.assertRaises(SystemExit):
                self.modules(text, opts)
            self.assertFalse((self.root / "out.zip").exists())

    def test_stats(self):
        from io import StringIO

        import numpy as np

        self.assertIn("B\t4\t2\t", self.call("cell-counts"))
        m = np.loadtxt(
            StringIO(self.call("weighted-adjacency")), skiprows=1, usecols=(1, 2, 3)
        )
        np.testing.assert_allclose(
            m,
            ((1 + np.corrcoef([[1, 2, 3], [3, 2, 1], [1, 0, 1]])) / 2) ** 2,
            atol=1e-12,
        )
        self.assertIn("X\t1\t1\t1\t1", self.call("contrast-summary"))
        self.assertEqual(
            self.call("ranked-sets").splitlines()[1:], ["Down\t2\t-1\t2", "Up\t2\t1\t2"]
        )

    def render_blocks(self, report, layout, extra=(), suffix="svg"):
        (self.root / "links.coords").write_text(report)
        (self.root / "layout.tsv").write_text("track\tid\tlength\n" + layout)
        args = command_parser("block-ribbons").parse_args(
            [
                "--input",
                str(self.root / "links.coords"),
                "--layout",
                str(self.root / "layout.tsv"),
                *extra,
                "-o",
                str(self.root / f"result.{suffix}"),
            ]
        )
        args.func(args)
        return Path(args.output).read_text()

    def test_layout_coords(self):
        layout = "ref\tA\t100\nq1\tA\t200\n"
        svg = ET.fromstring(
            self.render_blocks(
                "x.fa y.fa\nNUCMER\n[S1] [E1] | [S2] [E2]\n====\n1 10 | 20 11 | 10 10 | 98.5 | A A\n",
                layout,
            )
        )
        p = svg.find(".//{*}path[@data-dir]")
        self.assertEqual(p.get("data-dir"), "reverse")
        self.assertTrue(
            p.get("d").startswith("M120 317H170C170 214 170 214 170 111H220")
        )

    def test_layout_three_axes(self):
        second = self.root / "two.coords"
        second.write_text("5\t5\t1\t1\t1\t1\t100\tA\tC\n")
        marks = self.root / "marks.tsv"
        marks.write_text("track\tid\tstart\tend\tlabel\nq2\tC\t1\t1\t</script>&\n")
        data = self.render_blocks(
            "1 9 10 18 9 9 95 A B\n",
            "ref\tA\t20\nq1\tB\t20\nq2\tC\t10\n",
            ["--interactive", "--second", str(second), "--marks", str(marks)],
            "html",
        )
        self.assertIn('data-track="q2"', data)
        self.assertIn("&lt;/script&gt;&amp;", data)
        self.assertEqual(data.count("</script>"), 1)
        self.assertIn("2 blocks", data)

    def test_layout_errors(self):
        layout = "ref\tA\t20\nq1\tB\t20\n"
        report = "1 10 1 10 10 10 91 A B\n"
        for text, axes in [
            (report.replace("91", "101"), layout),
            (report.replace("10 10 91", "11 10 91"), layout),
            (report.replace("A B", "A C"), layout),
            (report, layout + "ref\tA\t15\n"),
            (report, layout.replace("20", "8")),
            (report, layout + "q2\tC\t100\n"),
            ("", layout),
        ]:
            with self.assertRaises(SystemExit):
                self.render_blocks(text, axes)
            self.assertFalse((self.root / "result.svg").exists())

    def test_layout_inferred(self):
        src = self.root / "data.coords"
        out = self.root / "plot.svg"
        args = command_parser("block-ribbons").parse_args(
            ["--input", str(src), "--auto-layout", "-o", str(out)]
        )
        row = "1 10 20 11 10 10 98.5 100 200 10 5 A B\n"
        for invalid in [
            row + row.replace("100", "101"),
            "1 10 20 11 10 10 98 A B\n",
            row.replace("200", "10"),
        ]:
            src.write_text(invalid)
            with self.assertRaises(SystemExit):
                args.func(args)
            self.assertFalse(out.exists())
        src.write_text(row)
        args.func(args)
        self.assertEqual(
            out.read_text(),
            self.render_blocks(
                "1 10 20 11 10 10 98.5 A B\n", "ref\tA\t100\nq1\tB\t200\n"
            ),
        )

    def test_layout_optional_paths(self):
        from oggi.plugins.rust_suite import options, sources

        parser = command_parser("block-ribbons")
        args = parser.parse_args(
            [
                "--input",
                "one",
                "--layout",
                "order",
                "--marks",
                "labels",
                "--second",
                "two",
                "-o",
                "result.svg",
            ]
        )
        self.assertEqual(set(sources(args)), {"one", "two", "order", "labels"})
        for extra in [
            "--marks labels",
            "--second two",
            "--interactive",
            "--layout order --interactive",
        ]:
            with self.assertRaises(ValueError):
                options(
                    parser.parse_args(
                        ["--input", "one", "-o", "result.svg", *extra.split()]
                    )
                )

    def test_figures(self):
        for k, tag, n in [
            ("interval-view", "title", 4),
            ("tree-diagram", "text", 5),
            ("volcano-plot", "circle", 3),
            ("block-ribbons", "path", 2),
        ]:
            with self.subTest(k=k):
                data = self.call(k)
                self.assertEqual(len(ET.fromstring(data).findall(".//{*}" + tag)), n)
                if k == "tree-diagram":
                    self.assertIn("A &amp; B", data)

    def test_igv_html(self):
        import json
        from unittest.mock import patch

        with patch.dict(
            CASES, {"interval-view": "--input demo.bed --interactive -o browser.html"}
        ):
            (self.root / "demo.bed").write_text(
                "chr1\t0\t10\tA & B\nchr2\t20\t31\t</script><b>x</b>\nchr1\t1\t4\tQ\n"
            )
            html = self.call("interval-view")
            payload = html.split('id="data">', 1)[1].split("</script>", 1)[0]
            self.assertNotIn("<", payload)
            data = json.loads(payload)
            self.assertEqual(data["sizes"], {"chr1": 10, "chr2": 31})
            self.assertEqual(data["rows"][1][3], "</script><b>x</b>")
            self.assertIn("loadDefaultGenomes:false", html)
            self.assertIn("connect-src blob: data:", html)
            self.assertIn("The MIT License", html)
            self.assertIn("igv.createBrowser", html)
            self.assertEqual(html.lower().count("</script>"), 3)

    def test_igv_validation(self):
        from unittest.mock import patch

        for line in (
            "All\t0\t5",
            "chr1:2\t0\t5",
            "chr2\t0\t9007199254740992",
            "chr3\t5\t5",
        ):
            (self.root / "demo.bed").write_text(line)
            with patch.dict(
                CASES,
                {"interval-view": "--input demo.bed --interactive -o invalid.html"},
            ):
                with self.assertRaises(SystemExit):
                    self.call("interval-view")
                self.assertFalse((self.root / "invalid.html").exists())
        (self.root / "demo.bed").write_text(FILES["demo.bed"])
        for options in ("--interactive -o bad.svg", "-o bad.html"):
            with (
                patch.dict(CASES, {"interval-view": "--input demo.bed " + options}),
                self.assertRaises(SystemExit),
            ):
                self.call("interval-view")

    def test_invalid(self):
        for k, f, d in [
            (
                "weighted-adjacency",
                "matrix.tsv",
                FILES["matrix.tsv"].replace("1\t2\t3", "1\t1\t1"),
            ),
            ("cell-counts", "matrix.tsv", FILES["matrix.tsv"].replace("1", "-1")),
            ("ranked-sets", "sets.tsv", "term\titem\nX\tz\n"),
            (
                "contrast-summary",
                "results.tsv",
                FILES["results.tsv"].replace("0.01", "1.1"),
            ),
            ("tree-diagram", "tree.nwk", "(a,b;"),
            (
                "block-ribbons",
                "blocks.tsv",
                FILES["blocks.tsv"].replace("12\t20", "20\t20"),
            ),
        ]:
            with self.subTest(k=k):
                fixtures(self.root)
                (self.root / f).write_text(d)
                with self.assertRaises(SystemExit):
                    self.call(k)
                self.assertFalse((self.root / CASES[k].split()[-1]).exists())

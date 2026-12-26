"""Optional, offline statistical summaries of existing reports."""

import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from test_rust_fimo_collection import FIRST, SECOND
from test_rust_imports import FILES
from test_rust_instrument_qc import fixture
from test_rust_ipr_catalog import scan
from test_rust_ranbow_groups import item

from oggi import command_parser


def examples(root):
    with ZipFile(root / "shards.zip", "w") as z:
        z.writestr("0/ranbow.single.eval", item(tied=True))
    (root / "example.ab1").write_bytes(fixture(q20=2))
    with ZipFile(root / "reports.zip", "w") as z:
        z.writestr("a.tsv", scan() + scan("B", sig="SM2"))
        z.writestr("b.tsv", scan())
    (root / "families.tsv").write_text(
        "id\tentry\ttype\tname\nA\tIPR000001\tfamily\tA\nA\tIPR000002\tfamily\tB\n"
    )
    (root / "counts.tsv").write_text("item\tA\tB\nx\t4\t1\ny\t1\t4\nz\t3\t3\n")
    (root / "series.csv").write_text("ks_median\n0.2\n0.4\n0.6\n0.8\n")
    for name in ("pairs85.tsv", "test.meme"):
        (root / name).write_text(FILES[name])
    with ZipFile(root / "logs.zip", "w") as z:
        z.writestr("a.tsv", FIRST)
        z.writestr("b.tsv", SECOND)
    (root / "spans.paf").write_text(
        "q\t6\t0\t3\t+\tt\t6\t0\t3\t3\t3\t42\tcs:Z::3\nq\t6\t2\t5\t-\tt\t6\t3\t6\t3\t3\t42\tcs:Z::3\n"
    )
    (root / "graph.gfa").write_text(
        "S\tA\t*\tLN:i:10\nS\tB\t*\tLN:i:20\nL\tA\t+\tB\t+\t0M\n"
    )
    matrix = "--architecture --report-batch --entry-matrix --evidence "
    return {
        18: ("ranbow-eval", "shards.zip", ""),
        21: (
            "abif-quality",
            "example.ab1",
            "--instrument-qc --single-review --quality-cutoff 20 --review-min-percent 75",
        ),
        35: ("interpro-table", "reports.zip", matrix + "smart"),
        48: ("interpro-table", "reports.zip", matrix + "ipr"),
        49: ("family-members", "families.tsv", ""),
        65: ("set-similarity", "counts.tsv", "--copy-counts --cluster-sets"),
        67: ("lens-compare", "series.csv", "--peak-fit histogram"),
        75: ("motif-crosswalk", "pairs85.tsv", "--catalog test.meme"),
        76: ("fimo-summary", "logs.zip", "--collection"),
        77: ("paf-differences", "spans.paf", "--report"),
        84: ("gfa-view", "graph.gfa", "--topology"),
    }


def run(root, spec, out, enabled=True):
    tool, src, opts = spec
    flags = opts.split()
    if "--catalog" in flags:
        flags[-1] = str(root / flags[-1])
    if enabled:
        flags.append("--review-details")
    args = command_parser(tool).parse_args(
        ["--input", str(root / src), *flags, "-o", str(root / out)]
    )
    args.func(args)
    with ZipFile(root / out) as z:
        return {name: z.read(name) for name in z.namelist()}


def rows(data):
    return list(
        csv.DictReader(StringIO(data["review-details.tsv"].decode()), delimiter="\t")
    )


class ReviewDetails(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cases = examples(self.root)

    def test_review_and_default(self):
        expected = {
            18: ("tied_best", "1"),
            21: ("q20_mismatch", "1"),
            35: ("jaccard", "0.5"),
            48: ("jaccard", "1.0"),
            49: ("multiple_families", "1"),
            65: ("cv", "0.6"),
            67: ("median", "0.5"),
            75: ("state", "complete"),
            76: ("union", "3"),
            77: ("single_bp", "6"),
            84: ("known_length_bp", "30"),
        }
        for i, case in self.cases.items():
            with self.subTest(row=i):
                old = run(self.root, case, f"old{i}.zip", False)
                new = run(self.root, case, f"new{i}.zip")
                self.assertEqual(
                    set(new) - set(old),
                    {"review-details.tsv", "review-details.html"}
                    | ({"figures.html"} if i in {21, 67} else set()),
                )
                for name in old:
                    self.assertEqual(old[name], new[name], name)
                key, value = expected[i]
                self.assertEqual(rows(new)[0][key], value)
                if i == 77:
                    self.assertEqual(rows(new)[1]["multi_bp"], "1")
                if i == 75:
                    self.assertEqual(rows(new)[-1]["state"], "unmatched")
                if i == 65:
                    self.assertEqual(rows(new)[-1]["max_groups"], '["A","B"]')
                    self.assertEqual(
                        rows(
                            run(self.root, (case[0], "new65.zip", case[2]), "again.zip")
                        ),
                        rows(new),
                    )

    def test_missing_modes(self):
        for i in (21, 35, 65, 67, 76, 77, 84):
            with (
                self.subTest(row=i),
                self.assertRaisesRegex(SystemExit, "review-details"),
            ):
                run(self.root, (*self.cases[i][:2], ""), "bad.zip")

    def test_empty_pair(self):
        with ZipFile(self.root / "logs.zip", "w") as z:
            for name in ("a.tsv", "b.tsv"):
                z.writestr(name, FIRST.splitlines()[0] + "\n")
        row = rows(run(self.root, self.cases[76], "empty.zip"))[0]
        self.assertEqual((row["union"], row["jaccard"]), ("0", ""))

    def test_preview_escape_and_limit(self):
        (self.root / "counts.tsv").write_text(
            "item\tA\tB\n"
            + "".join(f"<x{i}>\t1\t0\n" for i in range(505))
            + "y\t0\t1\n"
        )
        result = run(self.root, self.cases[65], "large.zip")
        html = result["review-details.html"].decode()
        self.assertIn("&lt;x0&gt;", html)
        self.assertNotIn("<x0>", html)
        self.assertEqual(html.count("<tr>"), 501)
        self.assertEqual(len(rows(result)), 506)

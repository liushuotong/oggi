"""Exercise batch ABIF ZIP integrity, aggregation and filename masking."""

import csv
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

from test_rust_imports import abif, trace_fixture

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class BatchQuality(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="质量 检查 ")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.src = self.d / "input.ZIP"
        self.out = self.d / "out.zip"

    def invoke(self, items, *extra):
        with ZipFile(self.src, "w") as z:
            for k, v in items:
                z.writestr(k, v)
        args = command_parser("abif-quality").parse_args(
            ["--input", str(self.src), "-o", str(self.out), *extra]
        )
        args.func(args)
        return ZipFile(self.out)

    def test_batch(self):
        with self.invoke(
            [
                ("b/x.ABI", abif([0, 1])),
                ("a/x.ab1", abif([25, 30, 9, 30, 25], 1)),
                ("__MACOSX/._x.ab1", b"ignored"),
                ("a/", b""),
            ],
            "--quality-cutoff",
            "25",
        ) as z:
            rows = list(
                csv.reader(io.StringIO(z.read("samples.tsv").decode()), delimiter="\t")
            )
            self.assertEqual(
                rows[1],
                [
                    "S0001",
                    "a/x.ab1",
                    "5",
                    "23.800000",
                    "4",
                    "2",
                    "25",
                    "4",
                    "2",
                    "1",
                    "2",
                ],
            )
            self.assertEqual(rows[2][-3:], ["0", "", ""])
            self.assertEqual(
                z.read("summary.tsv").splitlines()[1], b"2\t7\t17.142857\t4\t2\t25\t4"
            )
            self.assertIn("S0001/quality.svg", z.namelist())
            self.assertNotIn("S0001/index.html", z.namelist())

    def test_traces_masked(self):
        with self.invoke(
            [("private.ab1", trace_fixture())], "--traces", "--hide-names"
        ) as z:
            self.assertIn("S0001/index.html", z.namelist())
            for name in z.namelist():
                self.assertNotIn("private", name)
                self.assertNotIn(b"private.ab1", z.read(name))

    def test_escape(self):
        with self.invoke(
            [("=1+1.ab1", abif([0])), ("<img>.ab1", abif([1]))], "--quality-cutoff", "0"
        ) as z:
            self.assertNotIn(b"<img>", z.read("index.html"))
            self.assertIn(b"./=1+1.ab1", z.read("samples.tsv"))
            self.assertIn(b"\t1\t1\t1\t1", z.read("samples.tsv"))

    def reject(self, items, *opts):
        with self.assertRaises(SystemExit):
            self.invoke(items, *opts)
        self.assertFalse(self.out.exists())

    def test_paths(self):
        link = ZipInfo("x.ab1")
        link.create_system = 3
        link.external_attr = 0o120777 << 16
        for name in ["../p.ab1", "/abs.ab1", "p\\x.ab1", "a/./p.ab1", "p.txt", link]:
            with self.subTest(name=name):
                self.reject([(name, abif([2]))])

    def test_invalid(self):
        good = abif([25])
        self.reject([])
        self.reject([("a.ab1", good), ("b.ab1", b"broken")])
        self.reject([("a.ab1", good)], "--traces")
        self.reject([("a.ab1", good)], "--quality-cutoff", "256")
        with self.assertWarns(UserWarning):
            self.reject([("a.ab1", good)] * 2)

    def test_limit(self):
        self.reject([(str(i) + ".ab1", abif([25])) for i in range(513)])

    def test_single_options(self):
        f = self.d / "single.ab1"
        f.write_bytes(abif([20, 30]))
        for opts in [["--hide-names"], ["--quality-cutoff", "22"]]:
            args = command_parser("abif-quality").parse_args(
                ["--input", str(f), "-o", str(self.out), *opts]
            )
            with self.assertRaises(SystemExit):
                args.func(args)
            self.assertFalse(self.out.exists())

    def review_rows(self, z):
        return list(
            csv.DictReader(io.StringIO(z.read("review.tsv").decode()), delimiter="\t")
        )

    def test_review_boundary(self):
        with self.invoke(
            [
                ("a.ab1", abif([20, 20, 0, 0])),
                ("b.ab1", abif([20, 0, 20, 0])),
                ("c.ab1", abif([0, 0, 0, 20])),
            ],
            "--review-min-percent",
            "50",
            "--review-min-run",
            "2",
        ) as z:
            rows = self.review_rows(z)
            self.assertEqual(
                [r["status"] for r in rows], ["meets_rules", "review", "review"]
            )
            self.assertEqual(
                [r["reasons"] for r in rows],
                ["", "short_run", "below_percent,short_run"],
            )

    def test_review_partial(self):
        with self.invoke(
            [
                ("alpha.ab1", b"bad"),
                ("beta.ab1", abif([30, 10])),
                ("gamma.ab1", trace_fixture()),
            ],
            "--allow-partial",
            "--traces",
            "--hide-names",
        ) as z:
            rows = self.review_rows(z)
            self.assertEqual(
                [r["status"] for r in rows], ["unreadable", "review", "readable"]
            )
            self.assertEqual(rows[0]["positions"], "")
            self.assertEqual(rows[1]["reasons"], "missing_trace")
            self.assertEqual(rows[2]["trace"], "available")
            self.assertTrue(z.read("summary.tsv").splitlines()[1].startswith(b"2\t"))
            self.assertNotIn("S0001/quality.svg", z.namelist())
            self.assertNotIn("S0002/index.html", z.namelist())
            self.assertIn("S0003/index.html", z.namelist())
            for f in z.namelist():
                for name in (b"alpha.ab1", b"beta.ab1", b"gamma.ab1"):
                    self.assertNotIn(name, z.read(f))

    def test_review_no_valid(self):
        self.reject([("bad.ab1", b"bad")], "--allow-partial")
        self.reject([("ok.ab1", abif([25])), ("../bad.ab1", b"bad")], "--allow-partial")

    def test_review_exact_fraction(self):
        with self.invoke(
            [("a.ab1", abif([25, 25, 0]))], "--review-min-percent", "67"
        ) as z:
            self.assertEqual(self.review_rows(z)[0]["reasons"], "below_percent")

    def test_review_limits(self):
        for opt, v in [
            ("--review-min-run", "-1"),
            ("--review-min-percent", "101"),
            ("--review-min-run", "1000001"),
        ]:
            self.reject([("a.ab1", abif([25]))], opt, v)

    def test_review_legacy(self):
        with self.invoke([("a.ab1", abif([0, 25]))]) as z:
            self.assertNotIn("review.tsv", z.namelist())

    def grid(self, z):
        return list(
            csv.DictReader(io.StringIO(z.read("grid.tsv").decode()), delimiter="\t")
        )

    def test_grid_tail(self):
        with self.invoke(
            [("a.abi", abif([0, 10, 20, 40, 0]))],
            "--profile-width",
            "3",
            "--quality-grid",
        ) as z:
            rows = self.grid(z)
            self.assertEqual([r["end"] for r in rows], ["3", "5"])
            self.assertEqual(
                [r["passing_percent"] for r in rows], ["33.333333", "50.000000"]
            )
            self.assertEqual([r["mean_q"] for r in rows], ["10.000000", "20.000000"])
            self.assertIn(b'href="grid.html"', z.read("index.html"))
            self.assertNotIn(b"@GRID@", z.read("grid.html"))

    def test_grid_partial(self):
        with self.invoke(
            [("b.ab1", b"invalid"), ("a.abi", abif([0])), ("c.ab1", abif([30, 40, 1]))],
            "--profile-width",
            "2",
            "--quality-grid",
            "--allow-partial",
        ) as z:
            rows = self.grid(z)
            self.assertEqual(
                [r["sample"] for r in rows], ["S0001", "S0002", "S0003", "S0003"]
            )
            self.assertEqual(rows[0]["mean_q"], "0.000000")
            self.assertEqual(rows[1]["mean_q"], "")
            self.assertEqual(rows[1]["status"], "unreadable")
            self.assertEqual(rows[-1]["start"], "3")

    def test_grid_mask(self):
        with self.invoke(
            [("private.ab1", abif([11, 23]))],
            "--profile-width",
            "2",
            "--quality-grid",
            "--hide-names",
        ) as z:
            self.assertFalse(any(b"private" in z.read(n) for n in z.namelist()))
            self.assertEqual(self.grid(z)[0]["sample"], "S0001")

    def test_grid_extremes(self):
        with self.invoke(
            [("a.ab1", abif([0, 255, 255]))],
            "--profile-width",
            "10",
            "--quality-grid",
            "--quality-cutoff",
            "255",
        ) as z:
            row = self.grid(z)[0]
            self.assertEqual(
                (row["min_q"], row["max_q"], row["mean_q"], row["passing"]),
                ("0", "255", "170.000000", "2"),
            )

    def test_grid_weighted(self):
        with self.invoke(
            [("a.ab1", abif([18, 20, 25, 32])), ("b.ab1", abif([40]))],
            "--profile-width",
            "3",
            "--quality-grid",
        ) as z:
            cells = self.grid(z)
            for group in self.profile(z):
                rows = [row for row in cells if row["start"] == group["start"]]
                for metric in ("positions", "passing"):
                    self.assertEqual(
                        int(group[metric]), sum(int(row[metric]) for row in rows)
                    )

    def test_grid_requires_width(self):
        self.reject([("a.ab1", abif([0]))], "--quality-grid")

    def test_grid_legacy(self):
        with self.invoke([("a.ab1", abif([25]))], "--profile-width", "1") as z:
            self.assertNotIn("grid.tsv", z.namelist())
            self.assertNotIn(b"grid.html", z.read("index.html"))

    def test_grid_size(self):
        self.reject(
            [(f"{i}.ab1", abif([1] * 10000)) for i in range(26)],
            "--profile-width",
            "1",
            "--quality-grid",
        )

    def profile(self, z):
        return list(
            csv.DictReader(io.StringIO(z.read("profile.tsv").decode()), delimiter="\t")
        )

    def test_profile_quantiles(self):
        with self.invoke(
            [("a.ab1", abif([0, 30, 40])), ("b.abi", abif([10, 20]))],
            "--profile-width",
            "2",
        ) as z:
            a, b = self.profile(z)
            self.assertEqual(
                [float(a[k]) for k in ("p10", "p25", "median", "p75", "p90")],
                [3, 7.5, 15, 22.5, 27],
            )
            self.assertEqual(
                [
                    a[k]
                    for k in (
                        "files",
                        "positions",
                        "q20_count",
                        "q30_count",
                        "passing_percent",
                    )
                ],
                ["2", "4", "2", "1", "50.000000"],
            )
            self.assertEqual(
                [b[k] for k in ("start", "end", "files", "positions", "median")],
                ["3", "3", "1", "1", "40.0"],
            )
            self.assertIn(b'href="profile.html"', z.read("index.html"))

    def test_profile_weight(self):
        with self.invoke(
            [("a.ab1", abif([0, 0, 0])), ("b.abi", abif([100]))],
            "--profile-width",
            "1000000",
        ) as z:
            self.assertEqual(self.profile(z)[0]["mean_q"], "25.000000")

    def test_profile_mask(self):
        with self.invoke(
            [("hidden.ab1", abif([255, 0])), ("oops.abi", b"x")],
            "--profile-width",
            "1",
            "--allow-partial",
            "--hide-names",
            "--quality-cutoff",
            "255",
        ) as z:
            self.assertEqual([r["passing"] for r in self.profile(z)], ["1", "0"])
            self.assertEqual([r["files"] for r in self.profile(z)], ["1", "1"])
            for f in z.namelist():
                self.assertNotIn(b"hidden.ab1", z.read(f))

    def test_profile_limit(self):
        self.reject(
            [("x.ab1", abif([1] * 10001))], "--profile-width", "1", "--allow-partial"
        )

    def test_profile_options(self):
        for value in ["-1", "1000001"]:
            self.reject([("a.ab1", abif([0]))], "--profile-width", value)

    def test_profile_off(self):
        with self.invoke([("a.ab1", abif([1]))]) as z:
            self.assertNotIn("profile.tsv", z.namelist())
            self.assertNotIn(b"profile.html", z.read("index.html"))

    def test_profile_single_file(self):
        path = self.d / "one.ab1"
        path.write_bytes(abif([30]))
        args = command_parser("abif-quality").parse_args(
            ["--input", str(path), "-o", str(self.out), "--profile-width", "1"]
        )
        with self.assertRaises(SystemExit):
            args.func(args)
        self.assertFalse(self.out.exists())

    def test_revisions_peak_join(self):
        fixture = trace_fixture(original=([0, 1, 2, 3, 5], [3, 35, 0, 15, 40]))
        with self.invoke(
            [("private.ab1", fixture)],
            "--compare-revisions",
            "--quality-cutoff",
            "30",
            "--hide-names",
            "--traces",
            "--profile-width",
            "2",
        ) as z:
            self.assertEqual(
                z.read("revision-summary.tsv").splitlines()[1],
                b"S0001\tcompared\t3\t2\t0\t1\t1\t1\t1\t1\t30",
            )
            self.assertEqual(
                z.read("S0001/revisions.tsv").splitlines()[1:],
                [
                    b"0\t1\t\t3\t\t\tonly_1\t",
                    b"1\t2\t1\t35\t20\t-15\tlower_2\tdown",
                    b"2\t3\t\t0\t\t\tonly_1\t",
                    b"3\t4\t2\t15\t30\t15\thigher_2\tup",
                    b"5\t5\t3\t40\t40\t0\tequal\tsame_side",
                ],
            )
            self.assertIn("profile.html", z.namelist())
            self.assertIn("S0001/index.html", z.namelist())
            self.assertNotIn(b"private.ab1", b"".join(z.read(n) for n in z.namelist()))

    def test_revisions_disjoint(self):
        with self.invoke(
            [("x.ab1", trace_fixture(original=([0, 2], [7, 8])))], "--compare-revisions"
        ) as z:
            self.assertIn(b"no_shared_peaks\t0\t2\t3", z.read("revision-summary.tsv"))
            self.assertEqual(z.read("S0001/revisions.tsv").count(b"only_2"), 3)

    def test_revisions_unpaired(self):
        with self.invoke(
            [("a.ab1", abif([1], 1)), ("b.ab1", abif([2], 2))], "--compare-revisions"
        ) as z:
            self.assertIn(b"S0001\tmissing_2", z.read("revision-summary.tsv"))
            self.assertIn(b"S0002\tmissing_1", z.read("revision-summary.tsv"))
            self.assertFalse(any(n.endswith("/revisions.tsv") for n in z.namelist()))

    def test_revisions_invalid(self):
        for pos in [[1, 1], [2, 1], [-1, 2], [1]]:
            with self.subTest(pos=pos):
                self.reject(
                    [("x.ab1", trace_fixture(original=(pos, [9, 8])))],
                    "--compare-revisions",
                )

    def test_revisions_partial(self):
        with self.invoke(
            [("a.ab1", trace_fixture(original=([3, 1], [9, 8]))), ("b.ab1", b"broken")],
            "--compare-revisions",
            "--allow-partial",
        ) as z:
            self.assertIn(b"S0001\tinvalid_comparison", z.read("revision-summary.tsv"))
            self.assertIn(b"S0002\tinvalid_quality", z.read("revision-summary.tsv"))
            self.assertIn("S0001/quality.tsv", z.namelist())
            self.assertNotIn("S0001/revisions.tsv", z.namelist())

    def test_revisions_single(self):
        path = self.d / "single.abi"
        path.write_bytes(trace_fixture(original=([1, 3, 4], [255, 0, 5])))
        args = command_parser("abif-quality").parse_args(
            [
                "--input",
                str(path),
                "-o",
                str(self.out),
                "--quality-cutoff",
                "25",
                "--compare-revisions",
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            self.assertIn(b"\t-235\tlower_2\tdown", z.read("revisions.tsv"))
            self.assertIn(
                b"\t2\t1\t1\t1\t1\t0\t1\t1\t25", z.read("revision-summary.tsv")
            )
            self.assertEqual(
                z.read("quality.tsv").splitlines()[1:], [b"1\t20", b"2\t30", b"3\t40"]
            )

    def test_revisions_disabled(self):
        with self.invoke([("x.ab1", trace_fixture(original=([2, 1], [7, 8])))]) as z:
            self.assertNotIn("revision-summary.tsv", z.namelist())
            self.assertNotIn("S0001/revisions.tsv", z.namelist())

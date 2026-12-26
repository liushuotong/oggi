"""WGDI ranked plot, ZIP handoff and selection rules."""

import csv
import gzip
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def line(q, t, s, e="1e-7"):
    return f"{q}\t{t}\t90\t10\t1\t0\t1\t10\t1\t10\t{e}\t{s}\n"


@unittest.skipUnless(executable(), "build Rust first")
class Ranked(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="绘图 测试 ")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for side in ["a", "b"]:
            (self.d / (side + ".lens")).write_text("Z\t100\t2\nA\t500\t8\n")
            (self.d / (side + ".gff")).write_text(
                "".join(
                    f"{'Z' if i <= 2 else 'A'}\t{side}{i}\t{i}\t{i * 5}\t+\t{i if i <= 2 else i - 2}\n"
                    for i in range(1, 11)
                )
            )
            with ZipFile(self.d / (side + ".zip"), "w") as z:
                z.write(self.d / (side + ".lens"), "genome.lens")
                z.write(self.d / (side + ".gff"), "genes.gff")
        self.out = self.d / "rank.zip"

    def invoke(self, hits, *extra, plain=False):
        src = self.d / "hits.tsv.gz"
        src.write_bytes(gzip.compress(hits.encode()))
        suffix = ".lens" if plain else ".zip"
        opts = [
            "--input",
            str(self.d / ("a" + suffix)),
            "--other",
            str(self.d / ("b" + suffix)),
            "--hits",
            str(src),
            "-o",
            str(self.out),
        ]
        if plain:
            opts += ["--gff-a", str(self.d / "a.gff"), "--gff-b", str(self.d / "b.gff")]
        args = command_parser("lens-compare").parse_args(opts + list(extra))
        args.func(args)
        with ZipFile(self.out) as z:
            ElementTree.fromstring(z.read("ranked.svg"))
            return list(
                csv.DictReader(
                    z.read("points.tsv").decode().splitlines(), delimiter="\t"
                )
            ), z.read("audit.tsv").splitlines()[1]

    def test_ranks(self):
        hits = "".join(line("a3", f"b{i}", 100 + i) for i in range(1, 11))
        data, audit = self.invoke(hits, "--repeat-number", "8")
        self.assertEqual(
            [x["color"] for x in data], ["gray", "gray"] + ["blue"] * 5 + ["red"]
        )
        self.assertEqual((data[-1]["x"], data[-1]["y"]), ("1.0", "0.3"))
        self.assertEqual(audit, b"10\t0\t0\t0\t0\t2\t8")

    def test_first_duplicate_and_tie(self):
        hits = (
            line("a1", "b1", 100)
            + line("a1", "b1", 300)
            + line("a1", "b2", 100)
            + line("a1", "b3", 101)
            + line("a1", "a1", 123)
            + line("a1", "x", 120)
            + line("a1", "b5", 99)
            + line("a1", "b4", 110, "1e-5")
        )
        data, audit = self.invoke(hits)
        self.assertEqual([x["rank"] for x in data], ["2", "3", "1"])
        self.assertEqual(audit, b"8\t2\t1\t1\t1\t0\t3")

    def test_reverse_end_plain(self):
        data, _ = self.invoke(
            line("b2", "a3", 250), "--blast-reverse", "--position", "end", plain=True
        )
        self.assertAlmostEqual(float(data[0]["y"]), 115 / 600)
        self.assertAlmostEqual(float(data[0]["x"]), 10 / 600)

    def reject(self, *args, **kw):
        with self.assertRaises(SystemExit):
            self.invoke(*args, **kw)
        self.assertFalse(self.out.exists())

    def test_invalid(self):
        for s in [
            "",
            line("a1", "b2", "NaN"),
            line("a1", "b2", 150, "-1"),
            "x\ty\n",
            line("unknown", "b1", 120),
        ]:
            self.reject(s)

    def test_conflict(self):
        for opts in [
            ["--multiple", "11"],
            ["--repeat-number", "0"],
            ["--max-p", "0.5"],
            ["--blocks", str(self.d / "a.lens")],
            ["--gff-a", str(self.d / "a.gff")],
        ]:
            self.reject(line("a1", "b1", 120), *opts)

    def test_positions(self):
        for f in [
            "Z\ta1\t1\t101\t+\t1\n",
            "X\ta1\t1\t3\t+\t1\n",
            "Z\ta1\t1\t3\t+\t1\nZ\ta2\t3\t5\t+\t1\n",
        ]:
            (self.d / "a.gff").write_text(f)
            self.reject(line("a1", "b1", 150), plain=True)

    def test_zip_contract(self):
        with ZipFile(self.d / "a.zip", "a") as z:
            z.writestr("extra", "unknown")
        self.reject(line("a1", "b1", 150))

    def chains(self, rows, *args, plain=False):
        self.invoke(rows, "--chain-blocks", *args, plain=plain)
        with ZipFile(self.out) as z:
            doc = ElementTree.fromstring(z.read("chains.svg"))
            blocks = list(
                csv.DictReader(
                    z.read("chains.tsv").decode().splitlines(), delimiter="\t"
                )
            )
            anchors = list(
                csv.DictReader(
                    z.read("anchors.tsv").decode().splitlines(), delimiter="\t"
                )
            )
            self.assertEqual(len(doc.findall(".//{*}polyline")), len(blocks))
            self.assertEqual(len(doc.findall(".//{*}circle")), len(anchors))
            self.assertEqual(
                z.read("collinearity.txt").count(b"# Alignment"), len(blocks)
            )
        self.out.unlink()
        return blocks, anchors

    def test_chains_both_directions(self):
        for reverse in (False, True):
            rows = "".join(
                line(f"a{i}", f"b{13 - i if reverse else i}", 200) for i in range(3, 11)
            )
            blocks, anchors = self.chains(rows)
            self.assertEqual(len(blocks), 1)
            self.assertEqual(blocks[0]["direction"], "minus" if reverse else "plus")
            self.assertEqual(blocks[0]["score"], "386")
            self.assertEqual(blocks[0]["estimated_p"], "0.0001")
            self.assertEqual([int(a["order1"]) for a in anchors], list(range(1, 9)))
            self.assertEqual(self.chains(rows, "--chain-p", "0"), ([], []))

    def test_chains_strands_and_rank(self):
        path = self.d / "b.gff"
        path.write_text(path.read_text().replace("\t+\t", "\t-\t"))
        rows = "".join(
            line(f"a{i}", "b1", 300) + line(f"a{i}", f"b{i}", 200) for i in range(3, 11)
        )
        blocks, anchors = self.chains(rows, plain=True)
        self.assertEqual(len(blocks), 1)
        self.assertEqual({r["grade"] for r in anchors}, {"30"})
        self.assertEqual({r["strand_product"] for r in anchors}, {"-1"})
        self.assertEqual(blocks[0]["score"], "226")

    def test_chains_gap_and_minimum(self):
        rows = "".join(line(f"a{i}", f"b{i}", 200) for i in [3, 4, 5, 7, 8, 9])
        self.assertEqual(self.chains(rows, "--chain-gap", "2"), ([], []))
        self.assertEqual(
            len(self.chains(rows, "--chain-gap", "2", "--chain-min", "3")[0]), 2
        )
        self.assertEqual(len(self.chains(rows, "--chain-gap", "3")[0]), 1)

    def test_chain_validation(self):
        for opts in [
            ["--chain-gap", "20"],
            ["--chain-blocks", "--position", "end"],
            ["--chain-blocks", "--chain-gap", "1"],
            ["--chain-blocks", "--chain-min", "2"],
            ["--chain-blocks", "--chain-p", "1.1"],
        ]:
            self.reject(line("a1", "b1", 200), *opts)

    def test_chain_stable_mode(self):
        rows = "".join(line(f"a{i}", f"b{i}", 200) for i in range(3, 11))
        self.assertEqual(self.chains(rows), self.chains(rows, "--stable-chains"))
        self.reject(rows, "--stable-chains")

    def segments(self, *opts):
        self.invoke(line("a3", "b3", 200), *opts)
        with ZipFile(self.out) as z:
            return list(
                csv.DictReader(
                    z.read("segments.tsv").decode().splitlines(), delimiter="\t"
                )
            )

    def test_order_bands(self):
        src = self.d / "left.tsv"
        src.write_text("A\t2\t6\t#abc\t4\nabsent\t1\t5\tred\t8\n")
        rows = self.segments(
            "--ancestor-left", str(src), "--ancestor-top", str(src), "--chain-blocks"
        )
        self.assertEqual([x["axis"] for x in rows], ["left", "left", "top", "top"])
        self.assertEqual(rows[1]["status"], "unknown_chromosome")
        self.assertEqual(
            [float(rows[0][k]) for k in ("from", "to", "opacity")], [0.4, 0.7, 0.5]
        )
        with ZipFile(self.out) as z:
            for file in ("chains.svg", "ranked.svg"):
                plot = ElementTree.fromstring(z.read(file))
                self.assertEqual(len(plot.findall(".//{*}rect[@class]")), 2)

    def test_end_bands(self):
        src = self.d / "top.tsv"
        src.write_text("A\t1\t4\tblue\t4\nZ\t1\t2\tred\t0\n")
        rows = self.segments("--ancestor-top", str(src), "--position", "end")
        self.assertAlmostEqual(float(rows[0]["from"]), 115 / 600)
        self.assertAlmostEqual(float(rows[0]["to"]), 125 / 600)
        self.assertEqual(rows[1]["status"], "zero_span")

    def test_bad_bands(self):
        src = self.d / "invalid.tsv"
        for row in [
            "",
            "A 1 2 red 1",
            "A\t1\t10\tred\t1",
            "A\t1\t4\tred\t0",
            "A\t3\t3\tred\t3",
            "A\t1\t3\turl(x)\t1",
            'A\t1\t3\t#abc"\t1',
        ]:
            src.write_text(row)
            self.reject(line("a1", "b1", 200), "--ancestor-top", str(src))

    def test_bands_require_hits(self):
        args = command_parser("lens-compare").parse_args(
            [
                "--input",
                str(self.d / "a.lens"),
                "--other",
                str(self.d / "b.lens"),
                "--ancestor-left",
                str(self.d / "a.gff"),
                "-o",
                str(self.d / "out.tsv"),
            ]
        )
        with self.assertRaises(SystemExit):
            args.func(args)

    def graded(self, hits, *opts):
        self.invoke(
            hits,
            "--chain-blocks",
            "--comparison",
            "chromosomes",
            "--repeat-number",
            "2",
            *opts,
        )
        with ZipFile(self.out) as z:
            return list(
                csv.DictReader(
                    z.read("chromosome-grades.tsv").decode().splitlines(),
                    delimiter="\t",
                )
            )

    def test_chromosome_counts_reset_and_cap(self):
        rows = self.graded(
            "".join(line(f"a{i}", "b1", 100 + i) for i in (6, 5, 4, 3, 2, 1))
        )
        self.assertEqual(
            [(r["query"], r["grade"]) for r in rows],
            [("a5", "25"), ("a4", "30"), ("a3", "50"), ("a2", "30"), ("a1", "50")],
        )

    def test_chromosome_nonplotted(self):
        rows = self.graded("".join(line("a1", f"b{i}", 100 + i) for i in (1, 2, 3)))
        self.assertEqual([r["plotted"] for r in rows], ["false", "true", "true"])
        self.assertEqual([r["cumcount"] for r in rows], ["0"] * 3)

    def test_chromosome_reverse(self):
        rows = self.graded(
            line("b2", "a3", 250) + line("b2", "a1", 300), "--blast-reverse"
        )
        self.assertEqual(
            [(r["query"], r["target"], r["grade"]) for r in rows],
            [("a3", "b2", "50"), ("a1", "b2", "50")],
        )

    def test_chromosome_invalid(self):
        self.reject(line("a1", "b1", 200), "--comparison", "chromosomes")
        self.reject(
            line("a1", "b1", 200),
            "--comparison",
            "chromosomes",
            "--chain-blocks",
            "--multiple",
            "2",
            "--repeat-number",
            "2",
        )

    def info(self, values=None, *opts):
        args = ["--chain-blocks", "--block-info"]
        if values is not None:
            src = self.d / "values.tsv"
            src.write_text(values)
            args += ["--pair-ks", str(src)]
        self.invoke(
            "".join(line(f"a{i}", f"b{i}", 300) for i in range(3, 9))
            + line("a3", "b4", 200),
            *args,
            *opts,
        )
        with ZipFile(self.out) as z:
            rows = list(csv.DictReader(z.read("blockinfo.csv").decode().splitlines()))
            return rows[0], {f: z.read(f) for f in z.namelist()}

    def test_info_missing(self):
        row, files = self.info()
        self.assertEqual(len(row), 24)
        self.assertNotIn("ks.svg", files)
        self.assertEqual(row["ks"], "_".join(["-1"] * 6))
        self.assertEqual(row["ks_median"], "-1")
        self.assertEqual(row["density1"], "1")
        self.assertAlmostEqual(float(row["tandem_ratio"]), 1 / 42)

    def test_info_pairs(self):
        row, files = self.info(
            "id1\tid2\tcustom\na3\tb3\t0\na3\tb3\t9\nb4\ta4\t2\na5\tb5\t-1\nb5\ta5\t3\na6\tb6\t1\nb6\ta6\t5\n",
            "--ks-column",
            "custom",
            "--max-p",
            "1",
        )
        self.assertEqual(row["ks"], "0_2_3_1_-1_-1")
        self.assertEqual(row["ks_median"], "1.5")
        self.assertEqual(row["ks_average"], "1.5")
        self.assertEqual(len(files["ks-points.tsv"].splitlines()), 5)
        ElementTree.fromstring(files["ks.svg"])

    def test_info_empty_plot(self):
        row, files = self.info("id1\tid2\tks_NG86\nx\ty\t1\n")
        self.assertEqual(len(files["ks-points.tsv"].splitlines()), 1)
        self.assertEqual(row["ks_average"], "-1")
        self.assertIn(b"0 unique points", files["ks.svg"])

    def test_info_bad_pairs(self):
        for data in [
            "id1\tid2\tk\n",
            "id1\tid2\tks_NG86\tks_NG86\n",
            "id1\tid2\tks_NG86\na3\tb3\tNaN\n",
            "id1\tid2\tks_NG86\n\tb3\t1\n",
        ]:
            with self.assertRaises(SystemExit):
                self.info(data)
            self.assertFalse(self.out.exists())

    def test_info_requires_chains(self):
        for opts in [
            ("--block-info",),
            ("--chain-blocks", "--info-repeat", "2"),
            ("--chain-blocks", "--block-info", "--info-repeat", "0"),
            ("--chain-blocks", "--block-info", "--ks-column", "other"),
        ]:
            self.reject(line("a1", "b1", 200), *opts)

    def corr(self, rows, *opts):
        src = self.d / "blocks.csv"
        src.write_text(
            "id,chr1,chr2,start1,end1,start2,end2,length,pvalue,tandem_ratio,homo1,homo2,block1,block2,ks,other\n"
            + "".join(s + ",extra\n" for s in rows)
        )
        args = command_parser("lens-compare").parse_args(
            [
                "--input",
                str(self.d / "a.lens"),
                "--other",
                str(self.d / "b.lens"),
                "--blocks",
                str(src),
                "--correspondence",
                "--corr-min",
                "2",
                "-o",
                str(self.out),
                *opts,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            ElementTree.fromstring(z.read("correspondence-ks.svg"))
            selected = list(
                csv.DictReader(z.read("correspondence.csv").decode().splitlines())
            )
            audit = list(
                csv.DictReader(
                    z.read("correspondence-audit.tsv").decode().splitlines(),
                    delimiter="\t",
                )
            )
            self.assertTrue(all(r["other"] == "extra" for r in selected))
            return [r["id"] for r in selected], audit

    def test_corr_longest_first_and_half(self):
        rows = [
            "s,A,A,1,2,1,2,2,0,0,0,1,1_2,1_2,1_1",
            "h,A,A,3,4,4,3,2,0,0,0,1,3_4,4_3,1_1",
            "l,A,A,1,3,1,3,3,0,0,0,1,1_2_3,1_2_3,1_1_1",
            "b,A,Z,1,2,1,2,2,0,0,0,1,1_2,1_2,1_1",
        ]
        selected, audit = self.corr(rows)
        self.assertEqual(selected, ["h", "l", "b"])
        self.assertEqual(audit[0]["status"], "overlap")
        self.assertEqual(audit[1]["new_fraction"], "0.5")

    def test_corr_inclusive_filters(self):
        rows = [
            "1,A,A,1,2,8,7,2,0.2,0.5,-1,0.3,1_2,8_7,_-1_3",
            "2,A,A,3,4,1,2,2,0.21,0,0,1,3_4,1_2,1_1",
            "3,A,A,5,6,1,2,2,0,0.51,0,1,5_6,1_2,1_1",
            "4,A,A,7,8,1,2,2,0,0,0,1,7_8,1_2,4_4",
        ]
        selected, audit = self.corr(
            rows, "--homo-index", "2", "--homo-low", "0.3", "--ks-low", "0"
        )
        self.assertEqual(selected, ["1"])
        self.assertEqual(
            [r["status"] for r in audit],
            ["selected", "pvalue", "tandem_ratio", "ks_fraction"],
        )

    def test_corr_tandem_and_unknown(self):
        rows = [
            "1,A,A,1,2,8,4,2,0,0,0,1,1_2,8_4,1_1",
            "2,B,A,1,2,1,2,2,0,0,0,1,1_2,1_2,1_1",
            "3,A,Z,1,2,1,2,2,0,0,-1,1,1_2,1_2,1_1",
        ]
        selected, audit = self.corr(
            rows, "--exclude-tandem", "--tandem-distance", "2", "--homo-low", "0"
        )
        self.assertEqual(selected, [])
        self.assertEqual(
            [r["status"] for r in audit],
            ["tandem_distance", "unknown_chromosome", "homology"],
        )

    def test_corr_invalid(self):
        for array in ["1_1", "0_1", "1_9", "1", "1_2_3"]:
            with self.assertRaises(SystemExit):
                self.corr([f"1,A,A,1,2,1,2,2,0,0,0,1,{array},1_2,1_1"])
            self.assertFalse(self.out.exists())

    def test_corr_options(self):
        for opts in [
            ("--corr-min", "2"),
            ("--correspondence",),
            ("--block-info", "--chain-blocks", "--correspondence", "--homo-index", "6"),
            ("--chain-blocks", "--block-info", "--correspondence", "--ks-low", "4"),
        ]:
            self.reject(line("a1", "b1", 200), *opts)

    def peaks(self, rows, *extra):
        src = self.d / "density.csv"
        src.write_text(
            "chr1,chr2,start1,start2,end1,end2,block1,block2,length,pvalue,homo1,homo2,ks_median,ks\n"
            + "".join("A,A,1,2,4,5,1_2_3_4,2_3_4_5,4," + s + "\n" for s in rows)
        )
        args = command_parser("lens-compare").parse_args(
            [
                "--input",
                str(self.d / "a.lens"),
                "--other",
                str(self.d / "b.lens"),
                "--blocks",
                str(src),
                "--ks-peaks",
                "-o",
                str(self.out),
                *extra,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            ElementTree.fromstring(z.read("ks-density.svg"))

            def table(name):
                return list(
                    csv.DictReader(
                        z.read(name + ".tsv").decode().splitlines(), delimiter="\t"
                    )
                )

            return table("peak-summary"), table("ks-density"), table("peak-filter")

    def test_peaks_bandwidth(self):
        import math

        summary, grid, audit = self.peaks(["0,1,0,1,_0_1_2_-1", "0,1,0,2,1_2_3_-1"])
        self.assertEqual(len(grid), 500)
        self.assertEqual(float(grid[-1]["ks"]), 3)
        width = math.sqrt(0.5) * 2 ** (-0.2) / 3
        self.assertAlmostEqual(float(summary[0]["bandwidth"]), width)
        for row in grid:
            x = float(row["ks"])
            self.assertAlmostEqual(
                float(row["block_median"]),
                sum(math.exp(-0.5 * ((x - k) / width) ** 2) for k in (1, 2))
                / (2 * width * math.sqrt(2 * math.pi)),
            )
            self.assertEqual(row["block_average"], row["block_median"])
        self.assertEqual(summary[2]["samples"], "6")
        self.assertEqual(audit[0]["valid_pairs"], "3")

    def test_peaks_missing(self):
        summary, grid, _ = self.peaks(["0,1,0,-1,-1_-1_-1_-1", "0,1,0,1,1_1_1_1"])
        self.assertEqual(
            [r["status"] for r in summary], ["ok", "insufficient", "constant"]
        )
        self.assertEqual(grid[1]["all_pairs"], "")
        self.assertEqual(grid[1]["block_average"], "")

    def test_peaks_filters(self):
        _, _, audit = self.peaks(
            [
                "0.01,1,0,2,1_2_3_4",
                "0,1,-0.1,2,1_2_3_4",
                "0,1,0,2,1_2_3_4",
                "0,1,0,3,1_2_3_4",
            ],
            "--homo-index",
            "2",
            "--homo-low",
            "0",
            "--ks-low",
            "2",
            "--ks-high",
            "2",
        )
        self.assertEqual(
            [r["status"] for r in audit], ["pvalue", "homology", "selected", "median"]
        )

    def test_peaks_tandem(self):
        _, _, audit = self.peaks(
            ["0,1,0,1,0_1_2_3"], "--exclude-tandem", "--tandem-distance", "1"
        )
        self.assertEqual(audit[0]["status"], "tandem")

    def test_peaks_empty(self):
        summary, grid, audit = self.peaks(["0,1,0,1,0_1_2_3"], "--peak-length", "4")
        self.assertEqual(audit[0]["status"], "length")
        self.assertTrue(all(r["status"] == "insufficient" for r in summary))
        self.assertFalse(any(r["all_pairs"] for r in grid))

    def test_peaks_outside(self):
        summary, grid, _ = self.peaks(
            ["0,1,0,1,0_1_2_5", "0,1,0,2,2_2_2_2"],
            "--peak-start",
            "100",
            "--peak-end",
            "110",
        )
        self.assertEqual(float(grid[0]["ks"]), 100)
        self.assertEqual(summary[2]["samples"], "8")
        self.assertEqual(summary[2]["status"], "outside_grid")
        self.assertFalse(summary[2]["grid_max_ks"])

    def test_peaks_invalid(self):
        for opt in [
            ("--peak-length", "-1"),
            ("--peak-start", "3"),
            ("--peak-end", "0"),
            ("--corr-min", "2"),
        ]:
            with self.subTest(opt=opt), self.assertRaises(SystemExit):
                self.peaks(["0,1,0,1,0_1_2_3"], *opt)
        with self.assertRaises(SystemExit):
            self.peaks(["0,1,0,nan,0_1_2_3"])
        self.reject(line("a1", "b1", 200), "--ks-peaks")

    def retention(self, s, *extra, plain=False):
        matrix = self.d / "matrix.csv.gz"
        matrix.write_bytes(gzip.compress(s.encode()))
        opts = [
            "--input",
            str(self.d / ("a.lens" if plain else "a.zip")),
            "--alignment",
            str(matrix),
            "-o",
            str(self.out),
            *extra,
        ]
        if plain:
            opts += ["--gff-a", str(self.d / "a.gff")]
        args = command_parser("lens-compare").parse_args(opts)
        args.func(args)
        with ZipFile(self.out) as z:
            ElementTree.fromstring(z.read("retain.svg"))
            return {f: z.read(f).decode() for f in z.namelist()}

    def test_retention_edges(self):
        result = self.retention(
            "a1,x,.\na3,.,y\na2,.,y\na4,x,y\na5,x,.\n",
            "--retain-step",
            "1",
            "--index-gap",
            "1",
        )
        self.assertEqual(
            result["retain.tsv"].splitlines(),
            [
                "a1\t1.0\t0.0",
                "a3\t0.0\t1.0",
                "a2\t0.5\t0.5",
                "a4\t0.5\t1.0",
                "a5\t1.0\t0.5",
            ],
        )
        self.assertIn("A\t3\t2\t3\t1.0\t0.5", result["windows.tsv"])
        self.assertIn("Z\t1\t1\t1\t1.0\t0.0", result["windows.tsv"])

    def test_retention_neutral(self):
        raw = "a3,x,.\na4,x,y\na5,x,y\na6,x,y\na7,x,y\n"
        r = self.retention(raw, "--index-gap", "1", "--index-retention", "0")
        self.assertIn("1\t2\t1\t1\t1.0", r["pairs.tsv"])
        self.out.unlink()
        s = self.retention(
            raw,
            "--index-gap",
            "1",
            "--index-retention",
            "0",
            "--include-neutral",
            plain=True,
        )
        self.assertIn("1\t2\t1\t3\t0.3333333333333333", s["pairs.tsv"])
        self.assertEqual(r["retain.tsv"], s["retain.tsv"])

    def test_retention_all_neutral(self):
        r = self.retention(
            "a3,.,.\na4,x,y\n", "--index-gap", "1", "--index-retention", "0"
        )
        self.assertIn("1\t2\t0\t0\t0.0", r["pairs.tsv"])
        self.assertIn("No_diff,1(100.00%),1(100.00%)", r["pindex.csv"])

    def test_retention_single_column(self):
        r = self.retention("a1,NA\na2,g1\n", plain=True)
        self.assertIn("a1\t0.5", r["retain.tsv"])
        self.assertEqual(r["pindex.csv"], "")
        self.assertTrue(r["summary.tsv"].endswith("1\t0\tfalse\t\n"))

    def test_retention_three_columns(self):
        r = self.retention("a3,foo,.,bar\na4,foo,.,bar\n", "--index-retention", "0")
        self.assertEqual(len(r["pairs.tsv"].splitlines()), 4)
        self.assertIn("0.6666666666666666", r["summary.tsv"])

    def test_retention_limits(self):
        for raw in [
            "",
            "missing,x,y\n",
            "a2,x,y\na2,x,y\n",
            "a1\n",
            "a1,.\na2,x,y\n",
            "a1,?,x\n",
            "a1" + ",x" * 13,
        ]:
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                self.retention(raw)
            self.assertFalse(self.out.exists())

    def test_retention_modes(self):
        for opts in [
            ("--index-gap", "0"),
            ("--retain-step", "0"),
            ("--index-diff", "0.6"),
            ("--index-retention", "1.01"),
            ("--other", str(self.d / "b.zip")),
            ("--gff-a", str(self.d / "a.gff")),
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.retention("a1,x,y", *opts)
        self.reject(line("a1", "b1", 200), "--include-neutral")

    def matrix_blocks(self, rows, *extra, plain=False):
        src = self.d / "align.csv"
        src.write_text("id,chr1,chr2,length,block1,block2,ks,class1,class2\n" + rows)
        ext = ".lens" if plain else ".zip"
        opts = [
            "--input",
            str(self.d / ("a" + ext)),
            "--other",
            str(self.d / ("b" + ext)),
            "--blocks",
            str(src),
            "--make-alignment",
            "--retain-step",
            "1",
            "--index-gap",
            "1",
            "-o",
            str(self.out),
            *extra,
        ]
        if plain:
            opts += ["--gff-a", str(self.d / "a.gff"), "--gff-b", str(self.d / "b.gff")]
        args = command_parser("lens-compare").parse_args(opts)
        args.func(args)
        with ZipFile(self.out) as z:
            ElementTree.fromstring(z.read("alignment.svg"))
            return {f: z.read(f).decode() for f in z.namelist()}

    def test_matrix_gaps_classes(self):
        d = self.matrix_blocks("1,A,A,2,1_3,4_2,0_1,B,1\n2,A,A,1,1,2,0,A,1\n")
        self.assertEqual(
            d["alignment.csv"].splitlines()[:6],
            ["a1,,", "a2,,", "a3,b4,b6", "a4,,.", "a5,,b4", "a6,,"],
        )
        self.assertIn("2\tB\t1\t2\t1\t7\t0", d["alignment-classes.tsv"])
        self.assertIn("a3\t1.0\t1.0", d["retain.tsv"])

    def test_matrix_overlap(self):
        d = self.matrix_blocks("1,A,A,3,1_2_3,1_2_3,1_1_1,A,1\n2,A,A,1,1,4,1,A,2\n")
        self.assertIn("a3,b3\n", d["alignment.csv"])
        self.assertIn("1\tA\t2\t3\t0\t7\t1", d["alignment-classes.tsv"])

    def test_matrix_filter_dedup(self):
        d = self.matrix_blocks(
            "1,A,A,5,1_1_2_2_4,6_2_3_4_5,_-1_0_1_0_2,B,5\n",
            "--alignment-low",
            "0",
            "--alignment-high",
            "1",
            "--alignment-class",
            "class2",
            plain=True,
        )
        self.assertIn("a3,b4\na4,b5\na5,\n", d["alignment.csv"])
        self.assertIn("1\t5\t5\t2\t2\t1\tused", d["alignment-audit.tsv"])

    def test_matrix_reverse(self):
        d = self.matrix_blocks("1,Z,A,2,2_1,1_2,0_0,B,1\n", "--reverse-blocks")
        self.assertIn("a3,b2\na4,b1", d["alignment.csv"])

    def test_matrix_reverse_class(self):
        d = self.matrix_blocks(
            "1,Z,A,2,2_1,1_2,0_0,B,1\n2,A,A,1,3,4,1,C,2\n",
            "--reverse-blocks",
            "--alignment-class",
            "chr2",
        )
        self.assertEqual(
            [r.split("\t")[1] for r in d["alignment-classes.tsv"].splitlines()[1:]],
            ["A", "Z"],
        )
        self.assertIn("a3,,b2", d["alignment.csv"])

    def test_matrix_filtered(self):
        d = self.matrix_blocks("1,A,A,1,1,1,5,A,1\n2,X,A,1,1,1,0,A,1\n")
        self.assertIn("unknown_chromosome", d["alignment-audit.tsv"])
        self.assertIn("filtered", d["alignment-audit.tsv"])
        self.assertEqual(d["alignment.csv"].count(",\n"), 10)

    def test_matrix_errors(self):
        for row in [
            "1,A,A,1,1,20,0,A,X\n",
            "1,A,A,2,1,1_2,0_1,B,1\n",
            "1,A,A,1,1,1,0,,1\n",
            "1,A,A,1,1,1,0,A,1\n" * 2,
            "1,X,A,1,1,1,0,B,1\n",
        ]:
            with self.subTest(row=row), self.assertRaises(SystemExit):
                self.matrix_blocks(row)
            self.assertFalse(self.out.exists())

    def test_matrix_options(self):
        for opts in [
            ("--alignment-class", "unknown"),
            ("--alignment-high", "-2"),
            ("--alignment-low", "4"),
            ("--ks-peaks", "--reverse-blocks"),
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.matrix_blocks("1,A,A,1,1,1,0,B,1\n", *opts)
        self.reject(line("a1", "b1", 200), "--make-alignment")

    def karyo(self, text, *flags):
        src = self.d / "ancestral.tsv.gz"
        src.write_bytes(gzip.compress(text.encode()))
        args = command_parser("lens-compare").parse_args(
            ["--input", str(src), "--karyotype", *flags, "-o", str(self.out)])
        args.func(args)
        with ZipFile(self.out) as z:
            return (list(csv.DictReader(z.read("karyotype.tsv").decode().splitlines(), delimiter="\t")),
                    ElementTree.fromstring(z.read("karyotype.svg")))

    def test_karyotype_raw_coordinates(self):
        rows, svg = self.karyo("\ufeffB\t0\t9\t#abc\t3\nA\t2\t10\tred\t6\nB\t8\t12\tb\t0\n")
        self.assertEqual([r["column_0"] for r in rows], ["0", "1", "0"])
        self.assertEqual([float(r["opacity"]) for r in rows], [.5, 1, 0])
        self.assertEqual([r["height"] for r in rows], ["9", "8", "4"])
        bars = svg.findall(".//{*}rect[@class='segment']")
        self.assertEqual(len(bars), 3)
        self.assertAlmostEqual(float(bars[0].get("height")), 375)
        self.assertEqual(bars[0].get("x"), bars[2].get("x"))
        self.assertAlmostEqual(float(bars[2].get("y")), 90)
        self.assertEqual(bars[2].get("fill"), "#0000ff")

    def test_karyotype_width(self):
        rows, _ = self.karyo("03\t1\t3\tg\t1\n", "--karyotype-width", "0.8")
        self.assertEqual(rows[0]["chromosome"], "03")
        self.assertEqual(rows[0]["color"], "rgb(0%,50%,0%)")
        self.assertEqual(float(rows[0]["left"]), -.4)
        self.assertEqual(float(rows[0]["width"]), .8)

    def test_karyotype_escape(self):
        rows, svg = self.karyo("A&<x>\t0\t5\tred\t4")
        self.assertEqual(rows[0]["chromosome"], "A&<x>")
        self.assertFalse(svg.findall(".//{*}x"))
        self.assertIn("A&<x>", "".join(svg.itertext()))

    def test_karyotype_reject(self):
        for text in ["", "x\t0\t1\tred\t0", "x\t2\t1\tred\t1", "x\t0\t1\turl(a)\t2",
                     "x\t1\t1\tb\t2", "x\t1\t3\tr", "=f\t0\t1\tr\t2",
                     "x\t0\t9007199254740992\tr\t1", "x\t0\t1\tr\t-1"]:
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.karyo(text)
            self.assertFalse(self.out.exists())

    def test_karyotype_limits(self):
        for text in ["x\t0\t1\tr\t1\n" * 50001,
                     "".join(f"c{i}\t0\t1\tr\t1\n" for i in range(201))]:
            with self.assertRaises(SystemExit):
                self.karyo(text)

    def test_karyotype_modes(self):
        for opts in [("--karyotype-width", "0"), ("--karyotype-width", "1.1"),
                     ("--peak-fit", "gaussian"), ("--other", str(self.d / "a.lens")),
                     ("--make-alignment",), ("--figure-title", "other")]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.karyo("x\t0\t1\tg\t1", *opts)
            self.assertFalse(self.out.exists())

    def circle(self, matrix, regions=None, *extra, plain=False):
        matrix_path = self.d / "data.csv"
        matrix_path.write_text(matrix)
        opts = ["--input", str(self.d / ("a.lens" if plain else "a.zip")),
                "--circos", "--alignment", str(matrix_path), "-o", str(self.out)]
        if plain:
            opts.extend(["--gff-a", str(self.d / "a.gff")])
        if regions is not None:
            src = self.d / "links.tsv"
            src.write_text(regions)
            opts.extend(["--circle-regions", str(src)])
        args = command_parser("lens-compare").parse_args([*opts, *extra])
        args.func(args)
        with ZipFile(self.out) as z:
            def rows(name):
                return list(csv.DictReader(z.read(name).decode().splitlines(), delimiter="\t"))
            return rows("sectors.tsv"), rows("cells.tsv"), ElementTree.fromstring(z.read("circos.svg"))

    def test_circle_order(self):
        import math
        sectors, cells, svg = self.circle("a1,a3,.,missing\na3,a1,a2,NA\n")
        self.assertEqual([r["chromosome"] for r in sectors], ["Z", "A"])
        self.assertAlmostEqual(float(sectors[0]["start_rad"]), .06)
        self.assertAlmostEqual(float(cells[0]["angle_rad"]), .06+(2*math.pi-3.5*.05)/10)
        self.assertEqual([r["status"] for r in cells[:3]], ["mapped", "gap", "unknown_target"])
        self.assertEqual(len(svg.findall(".//{*}path[@class='bar']")), 3)
        self.assertEqual(len(svg.findall(".//{*}path[@class='arc']")), 8)

    def test_circle_end(self):
        import math
        sectors, cells, _ = self.circle("a3,a1\n", None, "--position", "end", "--circle-gap", "0.1", plain=True)
        self.assertEqual([r["length"] for r in sectors], ["100", "500"])
        self.assertAlmostEqual(float(cells[0]["angle_rad"]), .22+(2*math.pi-.35)*115/600)

    def test_circle_links(self):
        _, cells, svg = self.circle("a1,a3,a2\na3,a1,.\n", "Z\t1\t1\t#caf\n")
        self.assertEqual([r["link"] for r in cells], ["drawn", "not_reference", "outside", "outside"])
        self.assertEqual(cells[0]["target_rad"], cells[2]["angle_rad"])
        self.assertEqual(svg.find(".//{*}path[@class='link']").get("stroke"), "#caf")

    def test_circle_invalid_regions(self):
        for data in ["", "Z\t1\t2\tred\nZ\t2\t2\tb", "Z\t0\t2\tg", "A\t1\t9\tr",
                     "Z\t1\t1\turl(x)", "missing\t1\t1\tg"]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.circle("a1,a3\n", data)
            self.assertFalse(self.out.exists())

    def test_circle_bad_matrix(self):
        for data in ["", "unknown,a1", "a1,a2\na1,a3", "a1", "a1,=foo", "a1" + ",a2"*13]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.circle(data)
            self.assertFalse(self.out.exists())

    def test_circle_conflicts(self):
        for opts in [("--karyotype",), ("--circle-gap","0"), ("--other",str(self.d/"b.zip")),
                     ("--peak-fit","gaussian"), ("--gff-a",str(self.d/"a.gff"))]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.circle("a1,a2", None, *opts)

    def test_circle_missing_matrix(self):
        args = command_parser("lens-compare").parse_args(
            ["--input", str(self.d/"a.zip"), "--circos", "-o", str(self.out)])
        with self.assertRaisesRegex(SystemExit, "alignment"):
            args.func(args)

    def link_matrix(self, data, *extra, tracks=None, plain=False, regions=True):
        src = self.d / "chords.csv.gz"
        src.write_bytes(gzip.compress(data.encode()))
        opts = ["--input", str(self.d / ("a.lens" if plain else "a.zip")),
                "--circos", "--circle-links", str(src), "-o", str(self.out)]
        if plain:
            opts.extend(["--gff-a", str(self.d / "a.gff")])
        if tracks:
            path = self.d / "rings.csv"
            path.write_text(tracks)
            opts.extend(["--alignment", str(path)])
        if regions:
            path = self.d / "regions.tsv"
            path.write_text("Z\t1\t2\t#caf\nA\t1\t1\tred\n")
            opts.extend(["--circle-regions", str(path)])
        args = command_parser("lens-compare").parse_args([*opts, *extra])
        args.func(args)
        with ZipFile(self.out) as z:
            def rows(name):
                return list(csv.DictReader(z.read(name).decode().splitlines(), delimiter="\t"))
            return (rows("cells.tsv") if "cells.tsv" in z.namelist() else None,
                    rows("links.tsv"), ElementTree.fromstring(z.read("circos.svg")))

    def test_circle_independent(self):
        cells, links, svg = self.link_matrix("a2,a1,a3\na1,a2,.\n", tracks="a3,a1\na1,a3\n")
        self.assertEqual([c["link"] for c in cells], ["separate_matrix"]*2)
        self.assertEqual([c["link"] for c in links], ["drawn", "not_reference", "drawn", "gap"])
        self.assertEqual([c["column"] for c in links], ["1", "2", "1", "2"])
        self.assertEqual(len(svg.findall(".//{*}path[@class='link']")), 2)
        self.assertEqual(len(svg.findall(".//{*}path[@class='bar']")), 2)
        self.assertIn("3 references", "".join(svg.itertext()))

    def test_circle_only_links(self):
        cells, links, svg = self.link_matrix("a1,a3\na3,a1", plain=True)
        self.assertIsNone(cells)
        self.assertEqual([r["link"] for r in links], ["drawn", "drawn"])
        self.assertFalse(svg.findall(".//{*}path[@class='bar']"))
        self.assertEqual(len(svg.findall(".//{*}path[@class='arc']")), 2)
        self.assertIn("Links only", "".join(svg.itertext()))

    def test_circle_independent_unknown(self):
        _, links, _ = self.link_matrix("a1,unknown\na4,a1")
        self.assertEqual([r["link"] for r in links], ["unknown_target", "outside"])

    def test_circle_links_need_regions(self):
        with self.assertRaisesRegex(SystemExit, "circle-regions"):
            self.link_matrix("a1,a1", regions=False)
        self.assertFalse(self.out.exists())

    def test_circle_second_invalid(self):
        for data in ["", "a1,a3\na1,a2", "a1,a2\na3", "missing,a2"]:
            with self.subTest(data=data), self.assertRaises(SystemExit):
                self.link_matrix(data, tracks="a1,a3")
            self.assertFalse(self.out.exists())

    def test_circle_bad_dimensions(self):
        for opts in [("--circle-radius", "0"), ("--ring-width", "-0.2"),
                     ("--ring-width", "0.3"), ("--circle-radius", "inf")]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.link_matrix("a1,a2", *opts, tracks="a1,a2")
        with self.assertRaises(SystemExit):
            self.link_matrix("a1,a2", "--ring-width", "0.003")

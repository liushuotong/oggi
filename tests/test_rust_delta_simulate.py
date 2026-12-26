import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable

DATA = "CHROM\tPOS\tdeltaSNP\tDP.LOW\tDP.HIGH\nB\t1\t0.1\t4\t10\nA\t1\t-0.9\t40\t4\nA\t3\t0.7\t8\t10\n"


@unittest.skipUnless(executable(), "requires Rust")
class Simulation(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.path = self.root / "深度.tsv"
        self.out = self.root / "sim.zip"

    def call(self, text=DATA, opts=(), sizes="20", mode="simulate"):
        self.path.write_text(text)
        args = command_parser("delta-view").parse_args(
            [
                "--input",
                str(self.path),
                "--mode",
                mode,
                "--bulk-sizes",
                sizes,
                "--window-bp",
                "1",
                "--replications",
                "1000",
                "-o",
                str(self.out),
                *opts,
            ]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            data = {
                k: list(csv.DictReader(z.read(k).decode().splitlines(), delimiter="\t"))
                for k in z.namelist()
                if k.endswith(".tsv")
            }
        self.out.unlink()
        return data

    def test_repeat_and_order(self):
        a = self.call()
        b = self.call(DATA + "A\t4\t0.1\t3\t3\n")
        self.assertEqual(a["bounds.tsv"], b["bounds.tsv"][1:])
        self.assertEqual(
            a,
            self.call(
                "\n".join(DATA.splitlines()[:1] + DATA.splitlines()[:0:-1]) + "\n"
            ),
        )
        self.assertEqual([r["minDP"] for r in a["replay.tsv"]], ["4", "8", "4"])
        self.assertEqual(a["simulation.tsv"][0]["size_low"], "20")

    def test_depth_smoothing(self):
        d = self.call(
            opts=["--window-bp", "4", "--seed", "0", "--population", "RIL"], sizes="2,5"
        )
        self.assertEqual([int(r["tricubeDP"]) for r in d["replay.tsv"]], [5, 6, 4])
        self.assertEqual(d["simulation.tsv"][0]["size_low"], "5")

    def test_one_group_passes(self):
        d = self.call(
            opts=["--min-index", "1", "--population", "RIL", "--interval", "95"],
            sizes="1",
        )
        for r in d["bounds.tsv"]:
            self.assertTrue(650 < int(r["retained"]) < 850)
            self.assertEqual(float(r["lower_quantile"]), -1.0)
            self.assertEqual(float(r["CI_95"]), 1.0)
        self.assertFalse(d["regions.tsv"])

    def test_counts(self):
        text = "CHROM\tPOS\tAD_REF.LOW\tAD_REF.HIGH\tAD_ALT.LOW\tAD_ALT.HIGH\nA\t1\t6\t1\t1\t2\n"
        d = self.call(text, ["--counts", "--min-index", "0"])
        self.assertEqual(d["replay.tsv"][0]["minDP"], "3")
        self.assertEqual(d["bounds.tsv"][0]["retained"], "1000")
        self.assertEqual(len(d["bounds.tsv"]), 1)

    def test_explicit_depth(self):
        text = "CHROM\tPOS\tAD_REF.LOW\tAD_REF.HIGH\tAD_ALT.LOW\tAD_ALT.HIGH\tDP.HIGH\tDP.LOW\nA\t1\t2\t1\t1\t2\t6\t5\n"
        self.assertEqual(self.call(text, ["--counts"])["replay.tsv"][0]["minDP"], "5")

    def test_invalid(self):
        for opts in [["--bulk-sizes", s] for s in ["", "0", "2,-1", "1,2,3", "1.5"]] + [
            ["--min-index", "1.1"],
            ["--replications", "99"],
            ["--seed", "4294967296"],
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.call(opts=opts)
            self.assertFalse(self.out.exists())
        with self.assertRaises(SystemExit):
            self.call(mode="smooth")

    def test_rejected_inputs(self):
        for text in [
            DATA.replace("DP.LOW", "unknown"),
            DATA.replace("\t4\t10", "\t0\t10"),
            DATA.replace("\t4\t10", "\t-2\t10"),
        ]:
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.call(text)
            self.assertFalse(self.out.exists())

    def test_budget(self):
        data = (
            DATA.splitlines()[0]
            + "\n"
            + "".join(f"A\t{i}\t0\t{i}\t{i}\n" for i in range(1, 52))
        )
        with self.assertRaises(SystemExit):
            self.call(data, ["--replications", "1000000"])
        self.assertFalse(self.out.exists())

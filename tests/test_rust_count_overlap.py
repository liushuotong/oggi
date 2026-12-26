"""Round trips between numeric intersections and weighted clustering."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import unittest

from oggi import command_parser


class CountOverlap(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "matrix.tsv"
        self.src.write_text("item\tA\tB\tC\nx\t4\t1\t0\ny\t1\t4\t0\nz\t0\t0\t2\nw\t1\t1\t1\n")
        self.i = 0

    def export(self, *opts, src=None, cluster=False, numeric=True):
        self.i += 1
        self.out = self.root / f"{self.i}.zip"
        args = command_parser("set-similarity" if cluster else "set-overlap").parse_args([
            "--input", str(src or self.src), "-o", str(self.out),
            *(["--copy-counts"] if numeric else []),
            *(["--cluster-sets"] if cluster else []), *opts,
        ])
        args.func(args)
        with ZipFile(self.out) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_round_trip(self):
        original = self.export(cluster=True)
        weighted = self.out
        result = self.export("--interactive", "--min-copies", "2", src=weighted)
        archive = self.out
        self.assertEqual(result["members.tsv"], "set\titem\nA\tx\nB\ty\nC\tz\n")
        self.assertEqual(result["threshold.tsv"], "min_copies\tretained_items\n2\t3\n")
        self.assertEqual(result["copy-counts.tsv"], original["copy-counts.tsv"])
        self.assertEqual(original, self.export(src=archive, cluster=True))
        self.assertEqual(self.export("--interactive", src=archive), self.export("--interactive"))

    def test_default_positive(self):
        counts = self.export("--interactive")
        plain = self.root / "members.tsv"
        plain.write_text(counts["members.tsv"])
        binary = self.export("--interactive", numeric=False, src=plain)
        for name in ("upset.svg", "venn.svg", "intersections.tsv", "members.tsv"):
            self.assertEqual(counts[name], binary[name])
        self.assertIn("A\tw\n", counts["members.tsv"])

    def test_empty_group_keeps_axis(self):
        result = self.export("--min-copies", "4")
        self.assertNotIn("index.html", result)
        self.assertEqual(result["intersections.tsv"].splitlines()[0], "A\tB\tC\tcount")
        self.assertEqual(result["threshold.tsv"].splitlines()[1], "4\t2")
        self.assertIn("w\t1\t1\t1", result["copy-counts.tsv"])
        self.assertEqual(self.export(cluster=True, src=self.out), self.export(cluster=True))

    def test_bounds(self):
        for minimum in ("0", "-1", "4294967296", "5"):
            with self.subTest(minimum=minimum), self.assertRaises(SystemExit):
                self.export("--min-copies", minimum)
            self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(SystemExit, "requires --copy-counts"):
            self.export("--min-copies", "2", numeric=False)

    def test_bad_total(self):
        self.src.write_text("Orthogroup\tA\tB\tTotal\nx\t1\t2\t4\n")
        with self.assertRaisesRegex(SystemExit, "Total"):
            self.export("--interactive")
        self.assertFalse(self.out.exists())

    def test_special_names(self):
        self.src.write_text("item\t__proto__\t中\n</script>\t2\t3\nconstructor\t4\t1\n")
        html = self.export("--interactive")["index.html"]
        self.assertEqual(html.count("</script>"), 1)
        self.assertIn("downloadCounts", html)

import gzip
import tempfile
import unittest
import warnings
from pathlib import Path
from zipfile import ZipFile

from oggi import command_parser

HEADER = "motif_id\tsequence_name\tp-value\tq-value\tmatched_sequence\n"
FIRST = (
    HEADER
    + "A\tprivate1\t0.2\t.\tsecret\nA\tprivate1\t0.1\t0.4\tsecret\nB\tprivate2\t0\t0\tsecret\n"
)
SECOND = "sequence_name\tmotif_id\tp-value\nprivate1\tA\t0.05\nprivate3\tA\t0.2\nprivate4\tC\t1\n"
FILES = [
    ("private/", ""),
    ("private/z.tsv", FIRST),
    ("empty.tsv", HEADER),
    ("a.tsv.gz", gzip.compress(SECOND.encode(), mtime=0)),
]


class CollectionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "report.zip"

    def report(self, files=FILES, *flags):
        path = self.root / "input.zip"
        with ZipFile(path, "w") as z, warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for name, data in files:
                z.writestr(name, data)
        args = command_parser("fimo-summary").parse_args(
            ["--input", str(path), "--collection", *flags, "-o", str(self.out)]
        )
        args.func(args)
        with ZipFile(self.out) as z:
            return {k: z.read(k).decode() for k in z.namelist()}

    def test_matrix(self):
        report = self.report()
        self.assertEqual(
            report["matrix.tsv"].splitlines()[1:],
            [
                "A\t2\t4\t2\t1\t3\t2\t0\t2",
                "B\t1\t1\t1\t0\t0\t1\t0\t0",
                "C\t1\t1\t1\t0\t1\t0\t0\t1",
            ],
        )
        self.assertIn("T001\tA\t2\t1\t1\t0.1\t0.4", report["counts.tsv"])
        self.assertEqual(
            report["sources.tsv"].splitlines()[1:],
            ["T001\t2\t3\t2\t1", "T002\t3\t0\t0\t0", "T003\t4\t3\t2\t3"],
        )

    def test_private(self):
        report = self.report([("private.tsv", FIRST.replace("A\t", "</script>\t"))])
        self.assertEqual(report["index.html"].count("</script>"), 1)
        for text in ["private", "secret"]:
            self.assertNotIn(text, "".join(report.values()))

    def test_empty_table(self):
        report = self.report([("empty.tsv", HEADER)])
        self.assertEqual(len(report["matrix.tsv"].splitlines()), 1)
        self.assertIn("T001\t1\t0\t0\t0", report["sources.tsv"])

    def test_duplicates(self):
        with self.assertRaisesRegex(SystemExit, "Duplicate"):
            self.report([("a.tsv", HEADER)] * 2)
        self.assertFalse(self.out.exists())

    def test_member_error(self):
        with self.assertRaisesRegex(SystemExit, "T004"):
            self.report([*FILES, ("bad.tsv", FIRST.replace("0.4", "3"))])
        self.assertFalse(self.out.exists())

    def test_reject_archives(self):
        for files in [
            [],
            [("../f.tsv", HEADER)],
            [("f.tsv.gz", b"bad")],
            [("x.csv", HEADER)],
            [(f"{i}.tsv", HEADER) for i in range(129)],
        ]:
            with self.subTest(n=len(files)), self.assertRaises(SystemExit):
                self.report(files)
            self.assertFalse(self.out.exists())

    def test_modes(self):
        with self.assertRaisesRegex(SystemExit, "cannot be combined"):
            self.report(FILES, "--report")
        self.assertFalse(self.out.exists())

    def test_three_way(self):
        report = self.report([(f"{n}.tsv", FIRST) for n in range(3)])
        self.assertIn("A\t3\t6\t1\t2\t3\t2\t2\t2", report["matrix.tsv"])

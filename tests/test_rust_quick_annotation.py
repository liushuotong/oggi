import gzip
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def hit(target, score=20, evalue="1e-4"):
    return f"q\t{target}\t100\t3\t0\t0\t1\t3\t1\t3\t{evalue}\t{score}\n"


@unittest.skipUnless(executable(), "requires Rust")
class QuickAnnotationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / "q.fa"
        self.src.write_text(">q ignored\nACD\n>z\nDDD\n")
        self.ref = self.root / "r.fa"
        self.ref.write_text(
            ">a 标签 A\nACD\n>b 标签 A\nACD\n>c different\nACD\n>d\nACD\n"
        )
        self.out = self.root / "out.zip"
        self.hits = self.root / "hits.tsv.gz"

    def run_tool(self, *opts):
        args = command_parser("annotation-lookup").parse_args(
            [
                "--input",
                str(self.src),
                "--reference",
                str(self.ref),
                *opts,
                "-o",
                str(self.out),
            ]
        )
        args.func(args)

    def replay(self, data, *opts):
        self.hits.write_bytes(gzip.compress(data.encode()))
        with patch(
            "oggi.plugins.rust_suite.resolve_program", side_effect=AssertionError
        ):
            self.run_tool("--hits", str(self.hits), *opts)
        with zipfile.ZipFile(self.out) as z:
            self.assertEqual(z.read("hits.tsv").decode(), data)
            return {
                key: z.read(key).decode()
                for key in ["annotations.tsv", "review.tsv", "evidence.tsv"]
            }

    def test_ties_and_order(self):
        rows = [hit("c", 19, "0"), hit("a"), hit("b"), hit("a"), hit("c", 20, "0.1")]
        result = self.replay("".join(rows))
        self.assertEqual(result["annotations.tsv"], "id\tannotation\nq\t标签 A\nz\t\n")
        self.assertIn("q\tconsensus\t2\t1", result["review.tsv"])
        self.assertEqual(len(result["evidence.tsv"].splitlines()), 3)
        self.out.unlink()
        self.assertEqual(result, self.replay("".join(reversed(rows))))

    def test_ambiguous_and_empty(self):
        for targets, status in [
            ("ac", "conflict"),
            ("ad", "incomplete"),
            ("d", "unannotated"),
            ("", "no_hit"),
        ]:
            result = self.replay("".join(map(hit, targets)))
            self.assertIn("q\t" + status + "\t", result["review.tsv"])
            self.assertEqual(result["annotations.tsv"], "id\tannotation\nq\t\nz\t\n")
            self.out.unlink()

    def test_mapping_supersedes_titles(self):
        mapping = self.root / "labels.tsv"
        mapping.write_text("id\tannotation\na\ty\na\tx\na\tx\n")
        result = self.replay(hit("a"), "--mapping", str(mapping))
        self.assertEqual(result["annotations.tsv"], "id\tannotation\nq\tx\nq\ty\nz\t\n")
        self.out.unlink()
        self.assertIn(
            "q\tunannotated",
            self.replay(hit("b"), "--mapping", str(mapping))["review.tsv"],
        )

    def test_reject_invalid_hits(self):
        for row in [
            hit("unknown"),
            hit("a", "NaN"),
            hit("b", -1),
            hit("c").replace("1\t3", "1\t4"),
            "bad\n",
        ]:
            with self.assertRaises(SystemExit):
                self.replay(row)
            self.assertFalse(self.out.exists())

    def test_modes(self):
        self.hits.write_text(hit("a"))
        for args in [
            [],
            ["--fetch"],
            ["--hits", str(self.hits), "--diamond"],
            ["--hits", str(self.hits), "--fetch"],
            ["--hits", str(self.hits), "--threads", "2"],
            ["--diamond"],
        ]:
            with (
                patch("oggi.plugins.rust_suite.resolve_program", return_value=None),
                self.assertRaises(SystemExit),
            ):
                self.run_tool(*args)
            self.assertFalse(self.out.exists())

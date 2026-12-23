"""Small synthetic records only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate


class UtilityTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "output"

    def invoke(self, tool, content, **options):
        source = self.root / "source"
        source.write_text(content, encoding="utf-8")
        args = ["--input", str(source), "-o", str(self.out)]
        for name, value in options.items():
            if name in ("ids", "right"):
                path = self.root / name
                path.write_text(value, encoding="utf-8")
                value = str(path)
            args.extend(["--" + name, value])
        plan = validate([{"tool": tool, "args": args}])[0]
        self.assertEqual(plan["outputs"], [self.out.as_posix()])
        self.assertEqual(plan["inputs"], [source.as_posix()] +
                         [(self.root / k).as_posix() for k in options if k in ("ids", "right")])
        parsed = command_parser(tool).parse_args(args)
        parsed.func(parsed)
        return self.out.read_text(encoding="utf-8")

    def test_stats_and_no_clobber(self):
        text = self.invoke("fasta-stats", ">A desc\nTT-\nAT\n>B\nGG\n")
        self.assertEqual(text, "id\tlength\nA\t5\nB\t2\n")
        with self.assertRaisesRegex(SystemExit, "already exists"):
            self.invoke("fasta-stats", ">C\nAT\n")
        self.assertEqual(self.out.read_text(), text)

    def test_selection_exact_order(self):
        text = self.invoke("fasta-select", ">X1\nAT\n>X other\nAG\n>x\nT\n", ids="x\nX\n")
        self.assertEqual(text, ">X other\nAG\n>x\nT\n")

    def test_invalid_sequences_and_ids_leave_no_partial(self):
        for seq, ids in [(">a\nG\n", "b"), (">a\n", "a"), (">a\nC\n>a\nG\n", "a"),
                         ("missing header", "a"), (">a\nC\n", "a\na")]:
            with self.assertRaises(SystemExit):
                self.invoke("fasta-select", seq, ids=ids)
            self.assertFalse(self.out.exists())

    def test_left_join_repeated_ids_and_missing(self):
        text = self.invoke("table-join", "id\tv\nx\t1\ny\t2\nx\t3\n", right="name\tid\nQ\tx\n", key="id")
        self.assertEqual(text, "id\tv\tname\nx\t1\tQ\ny\t2\t\nx\t3\tQ\n")

    def test_invalid_right_table(self):
        for table in ["id\tv\nx\t1\nx\t2", "id\tv\n\t1", "missing\tv", "id\tid", "id\tv\nx"]:
            with self.assertRaises(SystemExit):
                self.invoke("table-join", "id\nx\n", right=table, key="id")
            self.assertFalse(self.out.exists())

"""Exercise table utilities via the real parser, desktop planner and Agent runner."""

import datetime
import gzip
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from oggi import command_parser
from oggi.agents.agents.desktop_workflow import prepare
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.readiness import inspect_plan
from oggi.agents.execution.executor import execute
from oggi.plugins import rust_tables

try:
    from openpyxl import Workbook
except ImportError:
    Workbook = None


class TableDispatch(unittest.TestCase):
    def test_missing_binary(self):
        with patch.dict(os.environ, OGGI_TABLES_BIN="nonexistent"):
            with self.assertRaises(ValueError):
                rust_tables.backend(SimpleNamespace(backend="rust"))
            self.assertIsNone(rust_tables.backend(SimpleNamespace(backend="auto")))

    def test_desktop_backend_status(self):
        from oggi.agents.agents import desktop_info, desktop_workflow

        with patch.dict(os.environ, OGGI_TABLES_BIN="nonexistent"):
            status = desktop_workflow.status()
            ready = desktop_info.query(None, "tool_status")["available"]
            for name in ("excel-to-tab", "batch-sub", "ena-transfer"):
                self.assertEqual(status[name], "missing")
                self.assertFalse(ready[name])
            self.assertTrue(ready["table-join"])
            self.assertEqual(ready["table-melt"], status["table-melt"] == "native")

    def test_missing_rules_and_escape(self):
        with TemporaryDirectory() as d:
            step = {
                "tool": "batch-sub",
                "args": ["--input", "a", "--rules", "b", "-o", "../bad"],
            }
            plan = validate([step])
            self.assertEqual(plan[0]["inputs"], ["a", "b"])
            issues = str(inspect_plan(plan, Path(d))["issues"])
            for message in ("Missing input: b", "inside the workspace"):
                self.assertIn(message, issues)


@unittest.skipUnless(rust_tables.executable(), "build oggi-tables first")
class RustTables(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="表 格 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "output"
        self.src = self.root / "input"
        self.right = self.root / "right.tsv"

    def call(self, tool, *extra):
        args = command_parser(tool).parse_args(
            ["--input", str(self.src), "-o", str(self.out), *map(str, extra)]
        )
        args.func(args)
        return self.out.read_bytes()

    def test_join_parity(self):
        self.src = self.root / "input.gz"
        self.src.write_bytes(
            gzip.compress(
                '\ufeffid\tnote\r\n甲\t"one\ntwo"\r\nB\tx\r\n甲\ty\r\n'.encode()
            )
        )
        self.right.write_text('v\tid\n"1\t2"\t甲\n', encoding="utf8")
        opts = ("--key", "id", "--right", self.right)
        reference = self.call("table-join", *opts, "--backend", "python")
        self.out.unlink()
        self.assertEqual(self.call("table-join", *opts, "--backend", "rust"), reference)
        with self.assertRaises(SystemExit):
            self.call("table-join", *opts)
        self.assertEqual(self.out.read_bytes(), reference)

    def test_default_join_keeps_strict_validation(self):
        self.right.write_text("id\tv\na\t1\n")
        for text in ('id\tnote\na\t"unfinished\n', 'id\tnote\na\tvalid\n\n'):
            self.src.write_text(text)
            with self.assertRaises(SystemExit):
                self.call("table-join", "--key", "id", "--right", self.right)
            self.assertFalse(self.out.exists())

    def test_join_failure_cleanup(self):
        self.right.write_text("id\tv\nx\t1\n")
        for text in ["id\tv\nx\t1\n", "id\tid\nx\tx\n", "id\nx\ny\t2\n", "id\nx\n  \n"]:
            self.src.write_text(text)
            with self.assertRaises(SystemExit):
                self.call(
                    "table-join",
                    "--key",
                    "id",
                    "--right",
                    self.right,
                    "--backend",
                    "rust",
                )
            self.assertEqual(set(self.root.iterdir()), {self.src, self.right})

    def test_sub_preview_and_replace(self):
        self.src.write_bytes("ab a 甲\r\naba".encode())
        self.right.write_text("from\tto\nab\ta\na\tx\n甲\t\n", encoding="utf8")
        opts = ("--rules", self.right)
        self.assertEqual(
            self.call("batch-sub", *opts, "--preview"),
            "from\tto\tmatches\nab\ta\t2\na\tx\t2\n甲\t\t1\n".encode(),
        )
        self.out.unlink()
        self.assertEqual(self.call("batch-sub", *opts), b"a x \r\nax")

    def test_bad_rules(self):
        self.src.write_text("a")
        for rules in [
            "a\tb\n",
            "from\tto\n",
            "from\tto\n\tx\n",
            "from\tto\na\tx\na\ty\n",
        ]:
            self.right.write_text(rules)
            with self.assertRaises(SystemExit):
                self.call("batch-sub", "--rules", self.right)
            self.assertFalse(self.out.exists())

    @unittest.skipUnless(Workbook, "install openpyxl for XLSX fixtures")
    def test_excel(self):
        self.src = self.root / "book.xlsx"
        book = Workbook()
        book.active["B2"] = "text"
        sheet = book.create_sheet("表 二")
        sheet.append(["001", None, "a\tb", "x\ny", datetime.date(2024, 2, 29)])
        book.save(self.src)
        self.assertEqual(self.call("excel-to-tab"), b"\t\n\ttext\n")
        self.out.unlink()
        self.assertEqual(
            self.call("excel-to-tab", "--sheet", "表 二"),
            b'001\t\t"a\tb"\t"x\ny"\t2024-02-29\n',
        )
        self.out.unlink()
        with self.assertRaises(SystemExit):
            self.call("excel-to-tab", "--sheet", "missing")
        sheet["G4"] = "=1+2"
        book.save(self.src)
        with self.assertRaisesRegex(SystemExit, "formula"):
            self.call("excel-to-tab", "--sheet", "表 二")
        self.assertFalse(self.out.exists())

    def test_store_join_and_native_report_roundtrip(self):
        self.right.write_text("id\tlabel\na\tA\nb\tB\n")
        (self.root / "left.tsv").write_text("id\tvalue\na\t1\nb\t2\n")
        actions = [
            ("table-join", "--input left.tsv --right right.tsv --key id --backend rust -o joined.tsv"),
            ("table-transpose", "--input joined.tsv -o flipped.tsv"),
            ("table-transpose", "--input flipped.tsv -o restored.tsv"),
        ]
        nodes = [
            dict(tool=tool, args=args, id=str(i), title=tool, detail=tool,
                 parents=[str(i - 1)] if i else [])
            for i, (tool, args) in enumerate(actions)
        ]
        session = SimpleNamespace(workspace=self.root, steps=[])
        view = prepare(session, {"tool": "workflow:custom", "nodes": nodes})
        self.assertEqual(view["issues"], [])
        plan = validate([{"tool": t, "args": a.split()} for t, a in actions])
        self.assertEqual(inspect_plan(plan, self.root)["depends_on"], [[], [1], [2]])
        _, record = execute(plan, self.root, Event(), lambda *_: None)
        self.assertEqual(record["status"], "completed", record)
        expected = b"id\tvalue\tlabel\na\t1\tA\nb\t2\tB\n"
        for name in ("joined.tsv", "restored.tsv"):
            self.assertEqual((self.root / name).read_bytes(), expected)
        self.assertTrue(inspect_plan(plan, self.root)["issues"])

    @unittest.skipUnless(Workbook, "install openpyxl for XLSX fixtures")
    def test_desktop_agent_pipeline(self):
        book = Workbook()
        for row in [["id"], ["A"], ["B"], ["A"]]:
            book.active.append(row)
        book.save(self.root / "in.xlsx")
        self.right.write_text("id\tv\nA\told\n")
        (self.root / "rules.tsv").write_text("from\tto\nold\tnew\n")
        actions = [
            ("excel-to-tab", "--input in.xlsx -o left.tsv"),
            (
                "table-join",
                "--input left.tsv --right right.tsv --key id --backend rust -o join.tsv",
            ),
            ("batch-sub", "--input join.tsv --rules rules.tsv -o result.tsv"),
        ]
        nodes = [
            {
                "tool": t,
                "args": a,
                "id": str(i),
                "title": t,
                "detail": t,
                "parents": [str(i - 1)] if i else [],
            }
            for i, (t, a) in enumerate(actions)
        ]
        session = SimpleNamespace(workspace=self.root, steps=[])
        self.assertEqual(
            prepare(session, {"tool": "workflow:custom", "nodes": nodes})["issues"], []
        )
        plan = validate([{"tool": t, "args": a.split()} for t, a in actions])
        self.assertEqual(inspect_plan(plan, self.root)["depends_on"], [[], [1], [2]])
        _, record = execute(plan, self.root, Event(), lambda *a: None)
        self.assertEqual(record["status"], "completed", record)
        self.assertEqual(
            (self.root / "result.tsv").read_bytes(), b"id\tv\nA\tnew\nB\t\nA\tnew\n"
        )
        self.assertEqual(inspect_plan(plan, self.root)["status"], "blocked")

"""Native workflow forms contain typed values, never executable commands."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class WorkflowForm(unittest.TestCase):
    def build(self, programs="#35,#49", rows=None):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "workflow.tsv"
            dst = Path(tmp) / "form.json"
            src.write_text("step\tflag\tlabel\tdefault\n" + (self.rows if rows is None else rows))
            args = command_parser("form-builder").parse_args([
                "--input", str(src), "--program", programs, "--oggi-form", "-o", str(dst)
            ])
            args.func(args)
            return json.loads(dst.read_text())

    rows = ("1\t--input\tSource\told files.zip\n1\t--output\tCache\tstep.zip\n"
            "2\t--input\tCache\tstep.zip\n2\t--output\tResult\tend.zip\n")

    def test_store(self):
        result = self.build()
        self.assertEqual(result["format"], "oggi-workflow-form")
        a, b = result["steps"]
        self.assertEqual([a["origin"]["row"], b["origin"]["row"]], [35, 49])
        self.assertEqual({r["key"]: r["value"] for r in a["fields"]}["evidence"], "smart")
        self.assertNotIn("args", a)

    def test_commands(self):
        a, b = self.build("random-select, random-select")["steps"]
        self.assertNotIn("origin", a)
        self.assertEqual(b["tool"], "random-select")

    def test_schema(self):
        with self.assertRaises(SystemExit):
            self.build(rows=self.rows + "2\t--report-batch\tBad\ttrue\n")

    def test_disconnected(self):
        with self.assertRaises(SystemExit):
            self.build(rows=self.rows.replace("step.zip", "other.zip", 1))

    def test_duplicate_output(self):
        for path in ("old files.zip", "step.zip", " "):
            with self.assertRaises(SystemExit):
                self.build(rows=self.rows.replace("end.zip", path))

    def test_invalid_step(self):
        for index in ("0", "3", "x", "1"):
            with self.assertRaises(SystemExit):
                self.build(rows=self.rows.replace("2\t--input", index + "\t--input"))

    def test_duplicate_fields(self):
        with self.assertRaises(SystemExit):
            self.build(rows=self.rows + "2\t--output\tBad\tfile.zip\n")

    def test_bad_program(self):
        for program in ("#35,#20", "#35,", "#35,invalid-tool", ",".join(["#35"] * 33)):
            with self.assertRaises(SystemExit):
                self.build(program)

    def test_max_steps(self):
        rows = "".join(f"{i}\t--input\tIn\tf{i}\n{i}\t--output\tOut\tf{i+1}\n" for i in range(1, 33))
        self.assertEqual(len(self.build(",".join(["random-select"] * 32), rows)["steps"]), 32)

    def test_missing_step(self):
        with self.assertRaises(SystemExit):
            self.build("#35,#49,#35")

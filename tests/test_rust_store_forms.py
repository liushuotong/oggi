"""Store rows and native form imports share one installed tool schema."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from oggi import command_parser
from oggi.agents.tools.categories import catalog
from oggi.plugins.rust_suite import FORM_FIELDS, native_form_config
from oggi.plugins.rust_tables import executable
from oggi.plugins.tbtools_map import records


@unittest.skipUnless(executable(), "requires Rust")
class StoreForms(unittest.TestCase):
    def build(self, tool, extra=""):
        with TemporaryDirectory() as d:
            src = Path(d) / "data.tsv"
            dest = Path(d) / "data.json"
            src.write_text("flag\tlabel\tdefault\n--input\tSource\tin.tsv\n" + extra)
            args = command_parser("form-builder").parse_args(
                ["--input", str(src), "--program", tool, "--oggi-form", "-o", str(dest)]
            )
            args.func(args)
            return json.loads(dest.read_text())

    def test_registry(self):
        tools = {
            t["name"]: t["fields"]
            for g in catalog()
            for t in g["tools"]
            if t.get("fields")
        }
        self.assertEqual(tools, FORM_FIELDS)
        for r in records():
            if r["command"]:
                config = native_form_config("#" + str(r["row"]))
                self.assertEqual(config["program"], r["command"])
                self.assertEqual(config["origin"]["code"], r["code"])
                self.assertEqual(config["preset"], r["preset"])
                self.assertIn(r["command"], tools)

    def test_excel(self):
        obj = self.build("#92", "--sheet\tSheet\t销量 2\n")
        self.assertEqual(obj["fields"][1]["value"], "销量 2")
        self.assertEqual(obj["tool"], "excel-to-tab")

    def test_batch(self):
        obj = self.build("#85", "--preview\tPreview\ttrue\n")
        self.assertIs(obj["fields"][1]["value"], True)

    def test_join(self):
        obj = self.build("#93", "--right\tRight\tright.tsv\n--backend\tEngine\trust\n")
        self.assertEqual(obj["origin"], {"row": 93, "code": "P00451"})
        self.assertEqual(obj["fields"][1]["kind"], "file")

    def test_bad_engine(self):
        with self.assertRaises(SystemExit):
            self.build("#93", "--backend\tEngine\tinvalid\n")

    def test_duplicate_code(self):
        a, b = self.build("#21"), self.build("#84")
        self.assertEqual(a["origin"]["code"], b["origin"]["code"])
        self.assertNotEqual(a["tool"], b["tool"])

    def test_shared_command(self):
        for row, evidence in [("#35", "smart"), ("#48", "ipr")]:
            fields = {x["key"]: x["value"] for x in self.build(row)["fields"]}
            self.assertEqual(fields["evidence"], evidence)
            self.assertTrue(fields["architecture"])

    def test_override(self):
        obj = self.build("#35", "--evidence\tSource\tall\n")
        self.assertEqual(
            [f["value"] for f in obj["fields"] if f["key"] == "evidence"], ["all"]
        )

    def test_unavailable(self):
        for q in ["#20", "#1", "#999", "P00640", "#"]:
            with self.assertRaises(SystemExit):
                self.build(q)

    def test_legacy(self):
        self.assertNotIn("origin", self.build("table-join"))

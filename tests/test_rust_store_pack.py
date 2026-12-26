"""Native form packages from an installed TBtools catalog."""
import csv
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.tbtools_map import records
from oggi.plugins.rust_suite import FORM_FIELDS


class StorePack(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "selection.txt"
        self.dest = self.root / "forms.zip"

    def export(self, spec, *extra):
        self.source.write_text(spec)
        args = command_parser("form-builder").parse_args([
            "--input", str(self.source), "--store-forms", *extra, "-o", str(self.dest)
        ])
        args.func(args)

    def test_every_installed_form(self):
        self.export("all\n")
        with ZipFile(self.dest) as z:
            index = list(csv.DictReader(io.StringIO(z.read("forms.tsv").decode()), delimiter="\t"))
            self.assertEqual(len(index), len(records()))
            expected = {"forms.tsv"}
            for row, entry in zip(records(), index):
                self.assertEqual(entry["原行"], str(row["row"]))
                self.assertEqual(entry["命令"], row["command"])
                if not row["command"]:
                    self.assertFalse(entry["表单"] or entry["参数表"])
                    continue
                expected.update([entry["表单"], entry["参数表"]])
                form = json.loads(z.read(entry["表单"]))
                self.assertEqual(form["origin"], dict(row=row["row"], code=row["code"]))
                self.assertEqual(form["tool"], row["command"])
                values = {f["key"]: f["value"] for f in form["fields"]}
                defaults = {f["key"]: "" if f["default"] is None else f["default"]
                            for f in FORM_FIELDS[row["command"]]}
                self.assertEqual(values, defaults | row["preset"])
            self.assertCountEqual(z.namelist(), expected)

    def test_identical_code_and_shared_command(self):
        self.export("\ufeff#98\r\n#97\n#84\n\n#21\n")
        with ZipFile(self.dest) as z:
            forms = [json.loads(z.read(n)) for n in z.namelist() if n.endswith(".json")]
            self.assertEqual([i["origin"]["row"] for i in forms], [21, 84, 97, 98])
            self.assertEqual(forms[0]["origin"]["code"], forms[1]["origin"]["code"])
            self.assertEqual(forms[2]["tool"], forms[3]["tool"])

    def test_invalid_selection_is_atomic(self):
        for text in ("", "all\n#21", "#21\n#021", "#21\n#37", "#21\n#999", "P00640", "../file", " " * 65537):
            with self.subTest(text=text[:20]), self.assertRaises(SystemExit):
                self.export(text)
            self.assertFalse(self.dest.exists())

    def test_conflicting_modes(self):
        for flags in (["--desktop"], ["--oggi-form"], ["--link-files"], ["--program", "echo"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.export("all", *flags)
        self.dest = self.root / "forms.json"
        with self.assertRaises(SystemExit):
            self.export("all")

    def test_parameter_table_rebuilds_json(self):
        self.export("#97")
        with ZipFile(self.dest) as z:
            self.source.write_bytes(z.read(next(n for n in z.namelist() if n.endswith(".tsv") and "/" in n)))
            expected = z.read(next(n for n in z.namelist() if n.endswith(".json")))
        out = self.root / "single.json"
        args = command_parser("form-builder").parse_args([
            "--input", str(self.source), "--oggi-form", "--program", "#97", "-o", str(out)
        ])
        args.func(args)
        self.assertEqual(out.read_bytes(), expected)

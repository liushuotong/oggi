"""Native OGGI form generation is data-only and tied to registered commands."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class NativeForm(unittest.TestCase):
    def build(self, rows, program="random-select", suffix=".json", flags=()):
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / "flags.tsv"
            dest = Path(tmp) / ("form" + suffix)
            src.write_text("flag\tlabel\tdefault\n" + rows)
            args = command_parser("form-builder").parse_args(
                [
                    "--input",
                    str(src),
                    "--program",
                    program,
                    "--oggi-form",
                    *flags,
                    "-o",
                    str(dest),
                ]
            )
            args.func(args)
            return json.loads(dest.read_text())

    def test_native(self):
        obj = self.build(
            "--input\t数据\tmy list.txt\n--count\t次数\t3\n--unique\t去重\ttrue\n--replace\t放回\tfalse\n"
        )
        self.assertEqual(obj["tool"], "random-select")
        self.assertEqual(
            [r["value"] for r in obj["fields"]], ["my list.txt", 3, True, False]
        )
        self.assertEqual(set(obj), {"tool", "fields", "version", "format"})

    def test_blank(self):
        self.assertEqual(self.build("--input\tFile\t\n")["fields"][0]["value"], "")

    def test_unknown_tool(self):
        with self.assertRaises(SystemExit):
            self.build("--count\tCount\t1\n", "not-a-command")

    def test_unknown_field(self):
        with self.assertRaises(SystemExit):
            self.build("--fake\tTest\t3\n")

    def test_duplicate(self):
        with self.assertRaises(SystemExit):
            self.build("--count\tN\t2\n" * 2)

    def test_numeric(self):
        for n in ["2.4", "9007199254740992", "NaN"]:
            with self.assertRaises(SystemExit):
                self.build(f"--count\tN\t{n}\n")

    def test_bool(self):
        with self.assertRaises(SystemExit):
            self.build("--unique\tToggle\tyes\n")

    def test_choice(self):
        with self.assertRaises(SystemExit):
            self.build("--ecc\tE\twrong\n", "qr-code")
        self.assertEqual(
            self.build("--ecc\tE\tM\n", "qr-code")["fields"][0]["value"], "M"
        )

    def test_desktop_conflict(self):
        with self.assertRaises(SystemExit):
            self.build("--count\tN\t3\n", flags=["--desktop"])

    def test_wrong_suffix(self):
        with self.assertRaises(SystemExit):
            self.build("--count\tN\t3\n", suffix=".zip")

    def test_empty(self):
        with self.assertRaises(SystemExit):
            self.build("")

"""Direct exports use the same Rust schema and presets as the store package."""

import io
import json
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.cli import _dispatch
from oggi.plugins.tbtools_map import records


class DirectForm(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "single.json"

    def native(self, text, output, *opts):
        src = self.root / "selection.txt"
        src.write_text(text)
        parsed = command_parser("form-builder").parse_args(
            ["--input", str(src), "--store-forms", *opts, "-o", str(output)]
        )
        parsed.func(parsed)

    def direct(self, query):
        _dispatch(["tbtools-map", query, "--form", str(self.dest)])

    def test_bundle_parity(self):
        archive = self.root / "all.zip"
        self.native("all", archive)
        with ZipFile(archive) as z:
            for r in records():
                i = r["row"]
                with self.subTest(row=i):
                    if not r["command"]:
                        with (
                            redirect_stderr(io.StringIO()),
                            self.assertRaises(SystemExit),
                        ):
                            self.direct(f"#{i}")
                        self.assertFalse(self.dest.exists())
                        continue
                    self.direct(f"#{i}")
                    self.assertEqual(
                        self.dest.read_bytes(),
                        z.read(f"json/{i:03}-{r['code']}-{r['command']}.json"),
                    )
                    self.dest.unlink()

    def test_no_guess(self):
        for q in [
            "P00640",
            "P00512",
            "ena-transfer",
            "interpro-table",
            "#000",
            "",
            "missing.example",
        ]:
            with (
                self.subTest(q=q),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                self.direct(q)
            self.assertFalse(self.dest.exists())

    def test_atomic(self):
        self.direct("P00060")
        original = self.dest.read_bytes()
        self.assertEqual(json.loads(original)["origin"]["row"], 35)
        with self.assertRaises(SystemExit):
            self.direct("#48")
        self.assertEqual(self.dest.read_bytes(), original)

    def test_native_must_be_one(self):
        for text in ["all", "#35\n#48", "#35\n#35", "#999", "#37", ""]:
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.native(text, self.dest, "--oggi-form")
            self.assertFalse(self.dest.exists())

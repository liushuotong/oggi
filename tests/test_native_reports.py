"""Exercise the actual Rust executable and the same parsers as the planner."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.tools import registry
from oggi.agents.tools.categories import catalog
from oggi.plugins.native_reports import REPORTS, executable, run

FIXTURES = Path(__file__).parent / "fixtures" / "native_reports"


class NativeReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "input data.tsv"
        self.source.write_bytes(b"source")
        self.dest = self.root / "new output.tsv"

    def test_no_fallback_or_partial_output(self):
        args = SimpleNamespace(input=self.source, output=self.dest)
        unknown = SimpleNamespace(name="unknown")
        with self.assertRaisesRegex(SystemExit, "Unknown native report"):
            run(unknown, args)
        with (
            patch.dict(os.environ, OGGI_TBTOOLS_BIN=str(self.root / "absent")),
            self.assertRaisesRegex(SystemExit, "Missing oggi-tbtools"),
        ):
            run(unknown, args)
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.source.read_bytes(), b"source")

    def test_output_guards(self):
        self.dest.write_bytes(b"keep")
        for path in [self.dest, self.source, self.root / "x" / ".." / "output"]:
            with self.assertRaises(SystemExit), patch("subprocess.run") as launch:
                run(
                    SimpleNamespace(name="unknown"),
                    SimpleNamespace(input=self.source, output=path),
                )
            launch.assert_not_called()
        self.assertEqual(self.dest.read_bytes(), b"keep")
        self.assertEqual(self.source.read_bytes(), b"source")

    def test_registered_fixtures(self):
        tools = [t["name"] for group in catalog() for t in group["tools"]]
        self.assertEqual(len(REPORTS), len({r.name for r in REPORTS}))
        real = subprocess.Popen
        binary = executable()

        def native_only(argv, *args, **kwargs):
            self.assertEqual(Path(argv[0]), binary)
            self.assertIn(binary.name, {"oggi-tbtools", "oggi-tbtools.exe"})
            return real(argv, *args, **kwargs)

        for report in REPORTS:
            name = report.name
            with self.subTest(plugin=name):
                self.assertEqual(tools.count(name), 1)
                self.assertIn(name, registry.names())
                self.assertIn("--input", registry.describe(name))
                (step,) = validate(
                    [{"tool": name, "args": ["--input", "i.tsv", "-o", "o.tsv"]}]
                )
                self.assertEqual(
                    (step["inputs"], step["outputs"]), (["i.tsv"], ["o.tsv"])
                )
                folder = FIXTURES / name
                for case in ("valid", "invalid"):
                    data = (folder / (case + ".tsv")).read_bytes()
                    self.source.write_bytes(data)
                    args = command_parser(name).parse_args(
                        ["--input", str(self.source), "-o", str(self.dest)]
                    )
                    with (
                        patch("subprocess.Popen", native_only),
                        patch.dict(os.environ, PATH="", JAVA_HOME=""),
                    ):
                        if case == "invalid":
                            with self.assertRaises(SystemExit):
                                args.func(args)
                            self.assertFalse(self.dest.exists())
                        else:
                            args.func(args)
                            self.assertEqual(
                                self.dest.read_bytes(),
                                (folder / "expected.tsv").read_bytes(),
                            )
                            self.dest.unlink()
                    self.assertEqual(self.source.read_bytes(), data)

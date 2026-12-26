"""Exercise both restore-sam modes through OGGI without a system indexer."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oggi import command_parser
from oggi.plugins.rust_tables import executable

SAM = "@SQ\tSN:s\tLN:10\nr\t0\ts\t2\t60\t2M3N2M\t*\t0\t0\tACGT\tIIII\n"


@unittest.skipUnless(executable() and os.name != "nt", "requires Rust and POSIX")
class Hisat(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="区域 测试 ")
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        for name, data in {
            "ref": ">chr\nNNACGTACGTACNN\n",
            "regions": "region\tchrom\tstart\tend\tlength\ns\tchr\t2\t12\t14\n",
            "reads": "@r\nACGT\n+\nIIII\n",
            "other": "@x\nACGT\n+\nIIII\n",
            "sam": SAM,
        }.items():
            (self.d / name).write_text(data)

    def invoke(self, text=SAM, *, count=8, extra=(), legacy=False, missing=False):
        for name, script in [
            (
                "hisat2-build-s",
                f"grep -qx ACGTACGTAC target.fa\nfor i in {' '.join(map(str, range(1, count + 1)))}; do echo x >regions.$i.ht2; done\n",
            ),
            ("hisat2-align-s", "cat >result.sam <<'EOF'\n" + text + "EOF\n"),
        ]:
            f = self.d / name
            f.write_text("#!/bin/sh\nset -eu\n" + script)
            f.chmod(0o755)
        argv = [
            "--input",
            str(self.d / ("sam" if legacy else "reads")),
            "--regions",
            str(self.d / "regions"),
            "-o",
            str(self.d / "out.sam"),
        ]
        if not legacy:
            argv += ["--reference", str(self.d / "ref")]
        args = command_parser("restore-sam").parse_args(argv + list(extra))
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            side_effect=lambda name: None if missing else str(self.d / name),
        ):
            args.func(args)
        return (self.d / "out.sam").read_text()

    def test_spliced(self):
        self.assertIn("r\t0\tchr\t4\t60\t2M3N2M", self.invoke())

    def test_legacy(self):
        self.assertIn("SN:chr\tLN:14", self.invoke(legacy=True, missing=True))

    def test_options(self):
        for opts in [
            {"count": 7},
            {"missing": True},
            {"legacy": True, "extra": ["--threads", "2"]},
            {"extra": ["--mate", str(self.d / "other")]},
        ]:
            with self.subTest(opts=opts), self.assertRaises(SystemExit):
                self.invoke(**opts)
            self.assertFalse((self.d / "out.sam").exists())

    def test_invalid_backend(self):
        for text in [
            SAM.replace("LN:10", "LN:12"),
            SAM.replace("r\t0", "x\t0"),
            SAM.replace("3N", "9N"),
            SAM.split("r\t0")[0],
        ]:
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.invoke(text)
            self.assertFalse((self.d / "out.sam").exists())

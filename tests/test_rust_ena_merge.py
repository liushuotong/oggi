"""Offline replay and integrity checks for split transfer results."""

import hashlib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


def cache(path, data):
    with ZipFile(path, "w") as z:
        manifest = "remote\tlocal\tstatus\n"
        for i, (key, value) in enumerate(data.items(), 1):
            name = f"{i:05}-{key.split('/')[-1]}"
            state = "retrieved" if value is not None else "failed"
            manifest += f"vol1/{key}\t{name}\t{state}\n"
            if value is not None:
                z.writestr(name, value)
        z.writestr("manifest.tsv", manifest)


def table(items):
    return "fastq_ftp\tfastq_bytes\tfastq_md5\n" + "".join(
        f"vol1/{k}\t{len(v)}\t{hashlib.md5(v).hexdigest()}\n" for k, v in items.items()
    )


@unittest.skipUnless(executable(), "requires Rust")
class Merge(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.root / "old.zip"
        self.b = self.root / "retry.zip"
        self.t = self.root / "table.tsv"
        self.dst = self.root / "out.zip"
        self.t.write_text(table({"a": b"aa", "b": b"bb", "c": b"cc"}))
        cache(self.a, {"a": b"aa", "b": None})
        cache(self.b, {"b": b"bb", "c": b"cc"})

    def run_tool(self, *extra, old=True):
        flags = ["--reuse", str(self.a)] if old else []
        args = command_parser("ena-transfer").parse_args(
            [
                "--input",
                str(self.t),
                *flags,
                "--reuse-retry",
                str(self.b),
                *extra,
                "-o",
                str(self.dst),
            ]
        )
        args.func(args)
        with ZipFile(self.dst) as z:
            return {n: z.read(n) for n in z.namelist()}

    def reject(self, *flags, **kwargs):
        with self.assertRaises(SystemExit):
            self.run_tool(*flags, **kwargs)
        self.assertFalse(self.dst.exists())

    def test_complete(self):
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            z = self.run_tool("--fetch")
        self.assertIn(b"0\t1\t2\t0\t0\t3", z["merge.tsv"])
        self.assertNotIn("retry.tsv", z)
        self.assertEqual(z["00002-b"], b"bb")
        self.assertEqual(z["manifest.tsv"].count(b"reused\tlocal"), 3)

    def test_partial(self):
        cache(self.b, {"b": b"bb"})
        z = self.run_tool()
        self.assertIn(b"vol1/c", z["retry.tsv"])
        self.assertNotIn(b"vol1/b", z["retry.tsv"])
        self.assertIn(b"missing\tplanned", z["sources.tsv"])

    def test_overlap(self):
        cache(self.b, {"a": b"aa", "c": b"cc"})
        z = self.run_tool()
        self.assertIn(b"both\treused", z["sources.tsv"])
        self.assertIn(b"1\t0\t1\t0\t1\t3", z["merge.tsv"])

    def test_conflict(self):
        cache(self.b, {"a": b"zz"})
        self.reject()

    def test_bad_retry(self):
        cache(self.b, {"c": b"zz"})
        self.reject()

    def test_unrelated(self):
        cache(self.b, {"x": b"xx"})
        self.reject()

    def test_same_basename(self):
        self.t.write_text(table({"x/a": b"1", "y/a": b"2"}))
        cache(self.a, {"x/a": b"1"})
        cache(self.b, {"y/a": b"2"})
        z = self.run_tool()
        self.assertEqual((z["00001-a"], z["00002-a"]), (b"1", b"2"))

    def test_incomplete_reference(self):
        self.t.write_text("vol1/a\nvol1/b\n")
        self.reject()

    def test_requires_previous(self):
        self.reject(old=False)

    def test_same_archive(self):
        self.b = self.a
        self.reject()

    def test_replay(self):
        self.run_tool()
        self.dst.rename(self.a)
        cache(self.b, {"c": b"cc"})
        self.assertIn(b"1\t2\t0\t0\t0\t3", self.run_tool()["merge.tsv"])

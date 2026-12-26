"""Numeric channel summaries must not change quality decisions."""

import csv
import io
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable
from test_rust_imports import trace_fixture, abif


def signal_fixture():
    data = trace_fixture()
    return data[:-56] + struct.pack(
        ">28h",
        *([0] * 7 + [-7] * 7 + [-32768, 0, 0, 4, 4, -1, 32767] + [1, 2, 4, 5, 5, 5, 5]),
    )


@unittest.skipUnless(executable(), "requires Rust")
class ChannelStats(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def output(self, data, *opts):
        src = self.root / "private.ab1"
        if isinstance(data, dict):
            src = src.with_suffix(".zip")
            with ZipFile(src, "w") as z:
                for name, value in data.items():
                    z.writestr(name, value)
        else:
            src.write_bytes(data)
        dest = self.root / "review.zip"
        args = command_parser("abif-quality").parse_args(
            ["--input", str(src), "-o", str(dest), *opts]
        )
        args.func(args)
        with ZipFile(dest) as z:
            result = {name: z.read(name) for name in z.namelist()}
        dest.unlink()
        return result

    def rows(self, result):
        return list(
            csv.DictReader(io.StringIO(result["channels.tsv"].decode()), delimiter="\t")
        )

    def test_constant(self):
        out = self.output(signal_fixture(), "--traces")
        rows = self.rows(out)
        self.assertEqual(len(rows), 4)
        self.assertEqual(
            [r["state"] for r in rows], ["all_zero", "constant", "varying", "varying"]
        )
        self.assertEqual(rows[0]["zeros"], "7")
        self.assertEqual(rows[1]["negative"], "7")
        self.assertEqual(rows[1]["mean"], "-7.000000")
        self.assertIn(b'href="channels.html"', out["index.html"])

    def test_ties_and_extremes(self):
        rows = self.rows(self.output(signal_fixture(), "--traces"))
        self.assertEqual(rows[2]["range"], "65535")
        self.assertEqual(rows[2]["mean"], "0.857143")
        self.assertEqual(rows[2]["negative"], "2")
        self.assertEqual(
            [(r["start"], r["end"], r["longest_run"]) for r in rows],
            [("0", "6", "7"), ("0", "6", "7"), ("1", "2", "2"), ("3", "6", "4")],
        )

    def test_batch(self):
        data = {"private.ab1": signal_fixture(), "a.abi": trace_fixture(revision=1)}
        out = self.output(data, "--traces", "--hide-names")
        self.assertEqual(
            [r["sample"] for r in self.rows(out)], ["S0001"] * 4 + ["S0002"] * 4
        )
        self.assertIn(b"../channels.html", out["S0002/index.html"])
        self.assertNotIn(b"private", b"".join(out.values()))

    def test_partial(self):
        out = self.output(
            {"a.ab1": abif([5]), "b.ab1": signal_fixture(), "c.qual": b">x\n10 11\n"},
            "--allow-partial",
            "--traces",
        )
        self.assertEqual([r["sample"] for r in self.rows(out)], ["S0002"] * 4)

    def test_no_traces(self):
        for out in [
            self.output(signal_fixture()),
            self.output({"a.ab1": abif([1])}, "--traces", "--allow-partial"),
        ]:
            self.assertNotIn("channels.tsv", out)
            self.assertNotIn(b"channels.html", out.get("index.html", b""))

    def test_decisions_unchanged(self):
        data = {"a.ab1": signal_fixture()}
        opts = ["--review-min-percent", "75"]
        before = self.output(data, *opts)
        after = self.output(data, *opts, "--traces")
        for f in ("samples.tsv", "summary.tsv", "S0001/quality.tsv"):
            self.assertEqual(before[f], after[f])
        self.assertEqual(
            before["review.tsv"].replace(b"not_requested", b"available"),
            after["review.tsv"],
        )

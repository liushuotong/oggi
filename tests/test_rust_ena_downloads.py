"""External client files, no network or credentials required."""
import os
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo

from oggi import command_parser
import test_rust_ena_merge as fixture


@unittest.skipUnless(fixture.executable(), "requires Rust")
class Downloads(unittest.TestCase):
    setUp = fixture.Merge.setUp

    def invoke(self, items, *opts):
        with ZipFile(self.a, "w") as z:
            for key, data in items.items():
                z.writestr(key, data)
        args = command_parser("ena-transfer").parse_args([
            "--input", str(self.t), "--import-downloads", str(self.a),
            "-o", str(self.dst), *opts,
        ])
        args.func(args)
        with ZipFile(self.dst) as z:
            return {key: z.read(key) for key in z.namelist()}

    def reject(self, *args):
        with self.assertRaises(SystemExit):
            self.invoke(*args)
        self.assertFalse(self.dst.exists())

    def test_partial(self):
        out = self.invoke({"private/a": b"aa", "vol1/c": b"cc", ".DS_Store": b"x"})
        self.assertIn(b"vol1/a\t00001-a\tunique_name\tsize+md5", out["import.tsv"])
        self.assertIn(b"vol1/c\t00003-c\tpath\tsize+md5", out["import.tsv"])
        self.assertNotIn(b"private", b"".join(out.values()))
        self.assertIn(b"vol1/b", out["retry.tsv"])
        self.assertEqual(out["00003-c"], b"cc")

    def test_complete(self):
        with patch.dict(os.environ, {"OGGI_ENA_AUTH": ""}), patch(
            "oggi.plugins.rust_suite.resolve_program", return_value=None
        ):
            out = self.invoke({"a": b"aa", "b": b"bb", "c": b"cc"}, "--fetch")
        self.assertNotIn("retry.tsv", out)
        self.assertEqual(out["manifest.tsv"].count(b"reused\tlocal"), 3)

    def test_retry(self):
        out = self.invoke({"private/a": b"aa", "=private/b": b"bb"}, "--reuse-retry", str(self.b))
        self.assertNotIn(b"private", b"".join(out.values()))
        self.assertNotIn("retry.tsv", out)
        self.assertIn(b"both", out["sources.tsv"])
        self.assertEqual(out["00003-c"], b"cc")

    def test_duplicated_basenames(self):
        self.t.write_text(fixture.table({"left/a": b"aa", "right/a": b"bb"}))
        self.reject({"a": b"aa"})
        out = self.invoke({"folder/vol1/left/a": b"aa", "vol1/right/a": b"bb"})
        self.assertEqual(out["00002-a"], b"bb")

    def test_wrong_explicit_path(self):
        self.reject({"vol1/other/a": b"aa"})

    def test_no_match(self):
        for key in ("unknown", "__MACOSX/a", "../a", "/a", "x\\a", "./a"):
            self.reject({key: b"aa"})

    def test_symlink(self):
        link = ZipInfo("a")
        link.external_attr = 0o120777 << 16
        self.reject({link: b"aa"})

    def test_repeated(self):
        self.reject({"a": b"aa", "vol1/a": b"aa"})

    def test_wrong_size_or_digest(self):
        for data in (b"a", b"ab"):
            self.reject({"a": b"aa", "b": data})

    def test_incomplete_metadata(self):
        self.t.write_text("vol1/a\n")
        self.reject({"a": b"aa"})

    def test_exclusive(self):
        self.reject({"a": b"aa"}, "--reuse", str(self.b))

    def test_audit_mixed(self):
        self.t.write_text(fixture.table({"a": b"aa", "b": b"bb", "c": b"cc", "d": b"dd"}))
        with patch("oggi.plugins.rust_suite.resolve_program",side_effect=AssertionError):
            out = self.invoke({"private/a":b"aa", "b":b"x", "c":b"yy"}, "--audit-downloads")
        self.assertEqual(set(out), {"audit.tsv", "summary.tsv", "retry.tsv"})
        self.assertNotIn(b"private", b"".join(out.values()))
        for path, state in zip("abcd", ["verified","size_mismatch","md5_mismatch","missing"]):
            self.assertIn(f"vol1/{path}\t{state}\t".encode(), out["audit.tsv"])
            self.assertIn(f"{state}\t1\t2\n".encode(), out["summary.tsv"])
        self.assertNotIn(b"vol1/a",out["retry.tsv"])
        self.t.write_bytes(out["retry.tsv"])
        self.dst.unlink()
        retried=self.invoke({"b":b"bb","c":b"cc","d":b"dd"})
        self.assertEqual(retried["manifest.tsv"].count(b"reused"),3)

    def test_audit_empty(self):
        result=self.invoke({}, "--audit-downloads")
        self.assertIn(b"missing\t3\t6", result["summary.tsv"])
        self.assertEqual(len(result["retry.tsv"].splitlines()),4)

    def test_audit_all_verified(self):
        data={"large": b"x"*200000, "tiny": b"y"}
        self.t.write_text(fixture.table(data))
        result=self.invoke(data, "--audit-downloads")
        self.assertEqual(set(result),{"summary.tsv","audit.tsv"})
        self.assertIn(b"verified\t2\t200001", result["summary.tsv"])

    def test_audit_unsafe(self):
        for names in ({"../a":b"aa"},{"unknown":b"aa"},{"a":b"aa","dir/a":b"aa"}):
            self.reject(names,"--audit-downloads")

    def test_audit_needs_checksums(self):
        self.t.write_text("vol1/a\n")
        self.reject({"a":b"aa"},"--audit-downloads")

    def test_audit_offline(self):
        for args in (["--resolve-runs"],["--fetch"],["--reuse-retry",str(self.b)],["--timeout-seconds","3"]):
            self.reject({"a":b"aa"},"--audit-downloads",*args)

    def test_audit_requires_zip(self):
        with self.assertRaises(SystemExit):
            args=command_parser("ena-transfer").parse_args(["--input",str(self.t),"--audit-downloads","-o",str(self.dst)])
            args.func(args)
        self.assertFalse(self.dst.exists())

    def test_audit_crc_failure(self):
        with ZipFile(self.a,"w") as z:
            z.writestr("a",b"aa")
            z.writestr("b",b"bb")
        raw=bytearray(self.a.read_bytes())
        raw[31]^=1
        self.a.write_bytes(raw)
        args=command_parser("ena-transfer").parse_args(["--input",str(self.t),"--import-downloads",str(self.a),"--audit-downloads","-o",str(self.dst)])
        args.func(args)
        with ZipFile(self.dst) as z:
            self.assertIn(b"vol1/a\tread_error",z.read("audit.tsv"))
            self.assertIn(b"vol1/b\tverified",z.read("audit.tsv"))

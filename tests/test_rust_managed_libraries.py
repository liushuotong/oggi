"""Offline checks of the two OGGI managed R libraries."""
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.plugins.rust_tables import executable


@unittest.skipUnless(executable(), "requires Rust")
class ManagedLibraries(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / ".local/share/oggi"
        self.list = self.home / "packages.txt"
        self.list.write_text("A\nbase\n")
        self.i = 0

    def package(self, name, version="1.0", extra="", profile="r"):
        path = self.root / f"{profile}-runtime/lib/R/library" / name / "DESCRIPTION"
        path.parent.mkdir(parents=True, exist_ok=True)
        (path.parent / "Meta").mkdir(exist_ok=True)
        (path.parent / "Meta/package.rds").write_bytes(b"marker")
        path.write_text(f"Package: {name}\nVersion: {version}\n" + extra)
        return path

    def call(self, *flags, scan=True):
        self.i += 1
        self.out = self.home / f"{self.i}.zip"
        args = command_parser("r-packages").parse_args([
            "--input", str(self.list), "-o", str(self.out),
            *(["--scan-libraries"] if scan else []), *flags,
        ])
        with (
            patch.dict(os.environ, HOME=str(self.home)),
            patch("oggi.plugins.rust_suite.resolve_program", side_effect=AssertionError("No R probe")),
            patch("oggi.plugins.rust_suite.seurat_runtime", side_effect=AssertionError("No R probe")),
        ):
            args.func(args)
        with ZipFile(self.out) as z:
            return {n: z.read(n).decode() for n in z.namelist()}

    def test_fields(self):
        self.package("base", "4.5.0")
        self.package("A", extra="Depends: R (>= 4.1),\r\n\tbase\nImports: B\nLinkingTo: C\nSuggests: X\nAuthor: PRIVATE\n")
        self.package("B")
        self.package("C")
        z = self.call()
        self.assertIn("A\t1.0\tR (>= 4.1), base\tB\tC", z["default.tsv"])
        self.assertIn("default\tA\t1.0\tok", z["checks.tsv"])
        self.assertIn("seurat\tA\t\tunavailable", z["checks.tsv"])
        self.assertNotIn("PRIVATE", "".join(z.values()))

    def test_two_profiles(self):
        for profile, version in [("r", "4.1"), ("seurat", "4.5")]:
            self.package("base", version, profile=profile)
            self.package("A", extra="Depends: R (>= 4.4)\n", profile=profile)
        z = self.call()
        self.assertIn("default\tA\t1.0\tblocked", z["checks.tsv"])
        self.assertIn("seurat\tA\t1.0\tok", z["checks.tsv"])
        self.assertIn("A -> R", z["issues.tsv"])

    def test_roundtrip(self):
        self.package("base")
        self.package("A", extra="Imports: B\n")
        initial = self.call()
        saved = self.out
        other = self.call("--from-snapshot", str(saved), scan=False)
        for name in ("default.tsv", "seurat.tsv", "dependencies.tsv", "checks.tsv", "issues.tsv"):
            self.assertEqual(initial[name], other[name])
        self.package("B")
        now = self.call("--baseline-snapshot", str(saved))
        self.assertIn("default\tA\tblocked\tok\t1\t0\trecovered", now["impact.tsv"])

    def test_missing_libraries(self):
        with self.assertRaises(SystemExit):
            self.call()
        self.assertFalse(self.out.exists())

    def test_corrupt_metadata(self):
        self.package("base")
        for text in ("Version: 7\n", "Imports: A (>= x)\n", "malformed", "\nPackage: B", "Imports: X\x00Y"):
            self.package("A", extra=text)
            with self.subTest(text=text), self.assertRaises(SystemExit):
                self.call()
            self.assertFalse(self.out.exists())

    def test_identity(self):
        self.package("base")
        self.package("A").write_text("Package: B\nVersion: 1\n")
        with self.assertRaises(SystemExit):
            self.call()

    def test_symlink(self):
        self.package("base")
        path = self.package("A")
        path.unlink()
        path.symlink_to(self.list)
        with self.assertRaises(SystemExit):
            self.call()

    def test_size(self):
        self.package("base")
        self.package("A", extra="Title: " + "a" * (1 << 20))
        with self.assertRaises(SystemExit):
            self.call()

    def test_incomplete_install(self):
        self.package("base")
        self.package("00LOCK-A")
        with self.assertRaises(SystemExit):
            self.call()

    def test_mode_conflicts(self):
        self.package("base")
        for mode in ("--snapshot", "--runtime-report"):
            with self.assertRaises(SystemExit):
                self.call(mode)

    def test_not_installed(self):
        self.package("base")
        path = self.package("A")
        (path.parent / "Meta/package.rds").unlink()
        result = self.call()
        self.assertIn("default\tA\tmissing_Meta/package.rds", result["skipped.tsv"])
        self.assertIn("default\tA\t\tmissing", result["checks.tsv"])

    def test_marker_symlink(self):
        self.package("base")
        path = self.package("A").parent / "Meta/package.rds"
        path.unlink()
        path.symlink_to(self.list)
        with self.assertRaises(SystemExit):
            self.call()

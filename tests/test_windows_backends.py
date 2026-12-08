import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.clustering import methods
from oggi.orthology import orthofinder, windows_rbh


class WindowsBackendTests(unittest.TestCase):
    def test_bundled_mcl_is_windows_only_and_respects_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            executable = root / "runtime/python.exe"
            mcl = root / "bin/mcl/mcl.exe"
            mcl.parent.mkdir(parents=True)
            mcl.touch()
            for platform, installed, expected in [
                ("win32", None, str(mcl)),
                ("win32", "external-mcl.exe", "external-mcl.exe"),
                ("darwin", None, None),
                ("linux", None, None),
            ]:
                with self.subTest(platform=platform, installed=installed), patch("sys.platform", platform), \
                        patch("sys.executable", str(executable)), patch.object(shutil, "which", return_value=installed):
                    self.assertEqual(methods.tool_path("mcl"), expected)

    def test_native_tools_take_precedence(self):
        for platform, binaries, fallback, search in [
            ("win32", {"diamond"}, True, "diamond"),
            ("win32", {"diamond", "orthofinder", "mmseqs"}, False, "mmseqs"),
            ("linux", {"diamond"}, False, "mmseqs"),
            ("darwin", {"diamond"}, False, "mmseqs"),
        ]:
            with self.subTest(platform=platform, binaries=binaries), patch("sys.platform", platform), \
                    patch.object(shutil, "which", side_effect=lambda name: name if name in binaries else None):
                self.assertEqual(orthofinder._windows_fallback(), fallback)
                self.assertEqual(methods.similarity_search_tool(), search)

    def test_reciprocity_ties_singletons_and_shared_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a = root / "species A.fa"
            b = root / "species B.fa"
            a.write_text(">001\nMKL\n>orphan\nMNF\n")
            b.write_text(">001\nMKL\n>copy\nMKL\n>NA\nMNF\n")
            # IDs in each proteome are sorted: A: 001,orphan; B: 001,NA,copy.
            def diamond(cmd, check):
                if cmd[1] == "blastp":
                    forward = Path(cmd[cmd.index("-q") + 1]).name == "species0.faa"
                    hits = ("0\t2\t100\n0\t4\t100\n1\t2\t40\n" if forward else
                            "2\t0\t100\n4\t0\t100\n")
                    Path(cmd[cmd.index("-o") + 1]).write_text(hits)
            with patch.object(subprocess, "run", side_effect=diamond):
                result = windows_rbh.run([b, a], root / "results", 2)
            df = orthofinder.parse_families(result, "OG")
            self.assertEqual(len(df), 5)
            self.assertCountEqual(df.groupby("ogg_cluster").size().tolist(), [3, 1, 1])
            self.assertEqual(set(df[df["gene_ID"] == "001"]["assembly_ID"]), {"species A", "species B"})
            self.assertIn("NA", df["gene_ID"].tolist())
            self.assertFalse(orthofinder.available_hog_levels(result))

    def test_failed_search_leaves_no_partial_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [root / "a.fa", root / "b.fa"]
            for path in paths:
                path.write_text(">s\nMKL\n")
            with patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "diamond")), \
                    self.assertRaises(subprocess.CalledProcessError):
                windows_rbh.run(paths, root / "out", 1)
            self.assertCountEqual(root.iterdir(), paths)

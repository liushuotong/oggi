"""Compatibility of the reorganized oggi Python distribution."""
from importlib import import_module
import os
from pathlib import Path
import re
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import oggi


class PackageLayoutTests(unittest.TestCase):
    def test_conda_recipe_tracks_the_python_version(self):
        root = Path(__file__).resolve().parents[1]
        for recipe in ("recipe.yaml", "core/recipe.yaml"):
            with self.subTest(recipe=recipe):
                text = (root / "conda-recipe" / recipe).read_text()
                version = re.search(r'^  version: "([^"]+)"$', text, re.MULTILINE)
                self.assertIsNotNone(version)
                self.assertEqual(version.group(1), oggi.__version__)

    def test_legacy_imports_share_the_canonical_module(self):
        legacy_imports = Path(__file__).resolve().parents[1] / "legacy_imports"
        for path in sorted(legacy_imports.glob("*.py")):
            with self.subTest(module=path.stem):
                module = import_module(path.stem)
                self.assertTrue(module.__name__.startswith("oggi."))
                self.assertIs(module, import_module(module.__name__))

    def test_windows_conda_rejects_desktop_bundle(self):
        installer = Path(__file__).resolve().parents[1] / "conda-recipe/install_windows.py"
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "dist").mkdir()
            recipe = root / "conda-recipe"
            recipe.mkdir()
            prefix = root / "prefix"
            version = oggi.__version__
            bundle = root / "dist" / f"oggi-{version}-windows-x64-cli.zip"
            required = ["oggi/oggi.exe", "oggi/bin/mcl/mcl.exe", "oggi/bin/mcl/cygwin1.dll",
                        f"oggi/runtime/Lib/site-packages/oggi-{version}.dist-info/METADATA"]
            with patch.dict(os.environ, PKG_VERSION=version, PREFIX=str(prefix), RECIPE_DIR=str(recipe)):
                for desktop_file in ("oggi/oggi-desktop.exe", "oggi/resources/app/main.cjs",
                                     "oggi/runtime/Lib/site-packages/oggi/desktop/extras.py"):
                    with ZipFile(bundle, "w") as archive:
                        for path in required + [desktop_file]:
                            archive.writestr(path, "")
                    with self.subTest(desktop_file=desktop_file):
                        with self.assertRaisesRegex(ValueError, "Desktop files found"):
                            runpy.run_path(str(installer))
                        self.assertFalse(prefix.exists())
                with ZipFile(bundle, "w") as archive:
                    for path in required:
                        archive.writestr(path, "")
                runpy.run_path(str(installer))
                self.assertTrue((prefix / "Scripts/oggi.bat").exists())
                self.assertTrue((prefix / "Library/libexec/oggi/oggi.exe").exists())

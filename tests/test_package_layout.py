"""Compatibility of the reorganized oggi Python distribution."""
from importlib import import_module
from pathlib import Path
import re
import unittest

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

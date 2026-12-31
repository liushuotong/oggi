"""Offline selection tests. No analysis or persistent environment changes."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import oggi
from oggi.agents.agents import diagnostics, environment
from oggi.agents.agents.conversation import Session
from oggi.agents.tools import registry


class DesktopEnvironment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.session = Session(root, lambda *_: None, mode="api")
        self.session.review_id = "old"
        self.session.steps = [{"tool": "identify", "args": ["--help"]}]
        self.prefix = root / "conda env" / "oggi"
        self.python = self.prefix / ("python.exe" if os.name == "nt" else "bin/python")
        self.python.parent.mkdir(parents=True)
        self.python.touch()
        self.mafft = self.python.parent / ("mafft.exe" if os.name == "nt" else "mafft")
        self.mafft.touch(mode=0o755)
        self.enter_patches = [
            patch.dict(os.environ, {"OGGI_REDUCE_RS": "bundled", "OGGI_SUBCOLI_LIB": "subcoli",
                                    "PYTHONPATH": "desktop", "CONDA_DEFAULT_ENV": "previous"}),
            patch.object(environment, "_selected", None),
            patch.object(environment, "_original", None),
            patch.object(diagnostics, "_interpreters", return_value=[(Path(sys.executable), True),
                                                                      (self.python, False)]),
            patch.object(diagnostics, "_inspect",
                         return_value={"error": "", "oggi": "3.2.0", "commands": ["identify", "unknown"]}),
        ]
        for item in self.enter_patches:
            item.start()
            self.addCleanup(item.stop)

    def test_conda_adapters_match_selected_cli_and_disappear_on_reset(self):
        from oggi.agents.agents import desktop_info
        from oggi.agents.analysis_dag.plan import step, validate
        legacy = {"tbtools-heatmap","tbtools-plugin"}
        native = {k:v for k,v in oggi.NATIVE_PARSERS.items() if k not in legacy}
        with patch.dict(oggi.NATIVE_PARSERS, native, clear=True), patch.object(
            diagnostics, "_inspect", return_value={"error":"","oggi":"3.3.0","commands":sorted(legacy)}
        ):
            self.assertTrue(legacy.isdisjoint(registry.names()))
            environment.apply(self.session, "conda")
            info = desktop_info.query(self.session, "tool_status")
            self.assertEqual({t["name"] for t in info["adapters"]}, legacy)
            args=["--plugin","demo","--input","a.tsv","-o","b.tsv"]
            self.assertEqual(validate([step("tbtools-plugin", args)])[0]["outputs"],["b.tsv"])
            self.assertEqual(registry.command("tbtools-plugin", args)[0], str(self.python))
            self.assertTrue(legacy.issubset(registry.names()))
            environment.apply(self.session, "bundled")
            self.assertTrue(legacy.isdisjoint(registry.names()))
            self.assertFalse(desktop_info.query(self.session, "tool_status")["adapters"])

    def test_explicit_selection_and_reset_preserve_draft_and_workspace(self):
        before = dict(os.environ)
        s = self.session
        steps, workspace, history = s.steps, s.workspace, s.history
        original = registry.command("identify", ["--help"])
        self.assertEqual(environment.current()["mode"], "bundled")
        self.assertEqual(before, dict(os.environ))
        info = environment.apply(s, "conda")
        self.assertEqual(info["commands"], ["identify"])
        self.assertEqual(info["path"], str(self.prefix))
        self.assertEqual(info["version"], "3.2.0")
        self.assertIsNone(s.review_id)
        self.assertTrue(s.plan_mode)
        self.assertIs(s.steps, steps)
        self.assertIs(s.history, history)
        self.assertEqual(s.workspace, workspace)
        self.assertNotIn("OGGI_REDUCE_RS", os.environ)
        self.assertNotIn("OGGI_SUBCOLI_LIB", os.environ)
        self.assertNotIn("PYTHONPATH", os.environ)
        self.assertEqual(registry.command("identify", ["--help"]),
                         [str(self.python), "-I", "-B", "-X", "utf8", "-m", "oggi", "identify", "--help"])
        self.assertEqual(Path(registry.command("mafft", ["sample.fa"])[0]), self.mafft)
        with self.assertRaisesRegex(ValueError, "unavailable"):
            registry.command("busco", [])
        s.review_id = "renewed"
        environment.apply(s, "conda")
        self.assertEqual(s.review_id, "renewed")
        self.assertEqual(environment.apply(s, "bundled")["version"], oggi.__version__)
        self.assertIsNone(s.review_id)
        self.assertEqual(dict(os.environ), before)
        self.assertEqual(registry.command("identify", ["--help"]), original)

    def test_choose_only_the_requested_discovered_interpreter(self):
        other = self.prefix / "another" / "bin" / "python"
        with patch.object(diagnostics, "_interpreters", return_value=[(other, False), (self.python, False)]):
            with self.assertRaises(ValueError):
                environment.apply(self.session, "conda", "/unknown")
            selected = environment.apply(self.session, "conda", str(self.python))
            self.assertEqual(selected["python"], str(self.python))

    def test_rejected_selections_do_not_change_existing_state(self):
        s = self.session
        before = dict(os.environ)
        with self.assertRaises(ValueError):
            environment.apply(s, "/not/an/interpreter")
        with patch.object(diagnostics, "_interpreters", return_value=[]), self.assertRaises(ValueError):
            environment.apply(s, "conda")
        with patch.object(diagnostics, "_inspect", return_value={"error": "Timeout"}), self.assertRaises(ValueError):
            environment.apply(s, "conda")
        self.assertEqual(environment.current()["mode"], "bundled")
        self.assertEqual(s.review_id, "old")
        self.assertEqual(before, dict(os.environ))
        environment.apply(s, "conda")
        active = dict(os.environ)
        s.run_state = ("run", "running")
        with self.assertRaises(ValueError):
            environment.apply(s, "bundled")
        s.run_state = ("run", "done")
        with patch.object(diagnostics, "_interpreters", return_value=[]), self.assertRaises(ValueError):
            environment.apply(s, "conda")
        self.assertEqual(environment.current()["mode"], "conda")
        self.assertEqual(dict(os.environ), active)
        self.python.unlink()
        with self.assertRaisesRegex(ValueError, "no longer available"):
            registry.command("identify", [])
        environment.apply(s, "bundled")
        self.assertEqual(before, dict(os.environ))

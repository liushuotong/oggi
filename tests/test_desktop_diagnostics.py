"""Offline coverage of local desktop diagnostics."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import oggi
from oggi.agents.agents import diagnostics, desktop_info


class DesktopDiagnostics(unittest.TestCase):
    def test_real_active_interpreter_and_read_only_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            session = SimpleNamespace(workspace=workspace)
            with patch.object(diagnostics, "_interpreters", return_value=[(Path(sys.executable), True)]):
                result = desktop_info.query(session, "diagnostics")
            active, = result["environments"]
            self.assertEqual(result["workspace"], str(workspace))
            self.assertTrue(result["writable"])
            self.assertEqual(list(workspace.iterdir()), [])
            self.assertTrue(active["active"])
            self.assertEqual(active["error"], "")
            self.assertEqual(active["oggi"], oggi.__version__)
            self.assertIn("Active environment", result["text"])
            self.assertIn("当前运行环境", result["zh"])
            status = desktop_info.query(session, "tool_status")
            self.assertIn(status["mode"], ("bundled", "conda"))
            self.assertTrue(status["available"]["newick"])
            self.assertIsInstance(status["available"]["blastp"], bool)
            help_row = desktop_info.query(session, "tools", "blastp")
            self.assertEqual(help_row["name"], "blastp")
            self.assertIn("text", help_row)
            checks = {p["name"]: p for p in active["packages"]}
            self.assertEqual(checks["oggi"]["status"], "ok")
            self.assertEqual(checks["pyhmmer"]["optional"], sys.platform != "win32")
            self.assertTrue(all(set(t) == {"name", "path"} for t in active["tools"]))

    def test_missing_import_and_broken_dependency_are_distinct(self):
        for missing, status in [("pyhmmer", "missing"), ("nested", "error")]:
            failure = ModuleNotFoundError("private details", name=missing)
            with patch.object(diagnostics.importlib, "import_module", side_effect=failure):
                result = diagnostics._package("pyhmmer", "pyhmmer")
            self.assertEqual(result["status"], status)
            self.assertNotIn("private details", str(result))

    def test_registered_conda_only_and_deduplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".conda").mkdir()
            valid = home / "custom env" / "oggi"
            other = home / "custom env" / "unrelated"
            for prefix in (valid, other):
                (prefix / "conda-meta").mkdir(parents=True)
                (prefix / "conda-meta/history").touch()
                (prefix / "bin").mkdir()
                (prefix / ("python.exe" if os.name == "nt" else "bin/python")).touch()
            (home / ".conda/environments.txt").write_text(
                f"{valid}\n{other}\n{valid}\nrelative/oggi\n", encoding="utf-8")
            found = list(diagnostics._interpreters(home))
            self.assertEqual(found[0], (Path(sys.executable), True))
            self.assertEqual(sum(valid in p.parents for p, _ in found), 1)
            self.assertFalse(any(other in p.parents for p, _ in found))

    def test_switch_only_needs_the_command_registry(self):
        with patch.object(diagnostics, "_package", wraps=diagnostics._package) as lookup:
            result=diagnostics._probe("", commands_only=True)
        lookup.assert_called_once_with("oggi","oggi")
        self.assertIn("research",result["commands"])
        self.assertIn("vcf-summary",result["commands"])

    def test_timeout_isolated_without_credential_or_workspace_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = Path(sys.executable)
            with patch.dict(os.environ, {"TEST_KEY": "sensitive"}), \
                 patch.object(diagnostics, "_interpreters", return_value=[(python, False)]), \
                 patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("sensitive", 25)) as run:
                result = diagnostics.report(Path(tmp) / "missing")
            self.assertFalse(result["writable"])
            self.assertEqual(result["environments"][0]["error"], "Timeout")
            self.assertIn("检查超时", result["zh"])
            self.assertNotIn("sensitive", str(result))
            self.assertEqual(run.call_args.args[0][:3], [str(python), "-I", "-B"])
            self.assertEqual(run.call_args.args[0][-1], "")
            self.assertNotIn("TEST_KEY", run.call_args.kwargs["env"])
            self.assertEqual(run.call_args.kwargs["cwd"], python.parent)

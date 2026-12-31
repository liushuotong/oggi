import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from oggi.agents.tools import workspace_tools as tools


class WorkspaceTools(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "project"
        self.root.mkdir()
        self.cancel = threading.Event()

    def call(self, action, **args):
        return tools.execute(action, args, self.root, self.cancel, "turn-1")

    def test_grep_glob_context_permissions_and_fallback(self):
        for name in ("tables/a.tsv", "tables/b.tsv", "misc.txt", ".git/log", ".oggi/log", ".env"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes("first\r\nMarker 3\r\nlast\r\n".encode())
        (self.root / "binary.tsv").write_bytes(b"Marker 3\0")
        (self.root / "private.tsv").write_text("Marker 3\npassword=example123\n")
        def check(action, path):
            if path == "tables/b.tsv":
                raise PermissionError("blocked")
        for binary in (tools.shutil.which("rg"), None):
            with patch.object(tools.shutil, "which", return_value=binary):
                result = tools.execute("grep", {"pattern": "Marker [0-9]", "glob": "*.tsv", "context_lines": 1},
                                       self.root, self.cancel, "turn-1", permission_check=check)
                self.assertEqual(result["matches"], [{"path": "tables/a.tsv", "line": 2, "text": "Marker 3",
                                                       "before": ["first"], "after": ["last"]}])
                self.assertEqual(len(self.call("grep", pattern="Marker")["matches"]), 3)
                self.assertTrue(self.call("grep", pattern="Marker", max_results=1)["truncated"])

    def test_large_grep_observation_is_readable(self):
        (self.root / "a.txt").write_text(("pattern " + "z" * 400 + "\n") * 60)
        result = self.call("grep", pattern="pattern")
        self.assertTrue(result["externalized"])
        self.assertEqual(len(json.loads((self.root / result["output_path"]).read_text())["matches"]), 60)

    def test_edit_backup_and_exact_replacement(self):
        name = "folder/table.txt"
        path = self.root / name
        first = "稻\r\n稻\r\n"
        self.assertEqual(self.call("write_file", path=name, content=first)["bytes"], len(first.encode()))
        for old in ("稻", "missing", ""):
            with self.assertRaises(ValueError):
                self.call("edit_file", path=name, old_string=old, new_string="x")
        self.assertEqual(path.read_bytes(), first.encode())
        result = self.call("edit_file", path=name, old_string="稻", new_string="rice", replace_all=True)
        self.assertEqual(result["replacements"], 2)
        self.assertEqual(result["backup"], ".oggi/backups/turn-1/" + name)
        again = self.call("write_file", path=name, content="new")
        self.assertEqual(path.read_text(), "new")
        self.assertEqual((self.root / result["backup"]).read_bytes(), first.encode())
        self.assertEqual((self.root / again["backup"]).read_bytes(), first.replace("稻", "rice").encode())

    def test_boundaries_and_failed_atomic_replace(self):
        for name in ("../other", ".env", ".git/config", ".oggi/agent-output/row", ".ssh/id_rsa"):
            with self.assertRaises(ValueError):
                self.call("write_file", path=name, content="data")
        if os.name == "posix":
            (self.root / "link").symlink_to(self.root.parent)
            with self.assertRaises(ValueError):
                self.call("write_file", path="link/oops", content="data")
        path = self.root / "existing.txt"
        path.write_text("keep")
        with patch.object(os, "replace", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                self.call("edit_file", path="existing.txt", old_string="keep", new_string="changed")
        self.assertEqual(path.read_text(), "keep")
        self.assertEqual([p.name for p in self.root.iterdir() if p.is_file()], ["existing.txt"])

    def test_command_outputs_and_validation(self):
        (self.root / "dir").mkdir()
        code = ("import os, sys\nprint('data row\\n' * 2000)\nprint(os.environ['EXAMPLE_API_KEY'])\n"
                "print(os.path.basename(os.getcwd()), flush=True)\nprint('bad value', file=sys.stderr)\nsys.exit(7)")
        with patch.dict(os.environ, {"EXAMPLE_API_KEY": "private-example-12345"}):
            result = self.call("run_command", argv=[sys.executable, "-c", code], cwd="dir")
        self.assertEqual((result["returncode"], result["status"]), (7, "failed"))
        self.assertIn("dir", result["output"])
        self.assertIn("bad value", result["output"])
        self.assertTrue(result["truncated"])
        self.assertLessEqual(len(result["output"]), 6000)
        log = (self.root / result["log"]).read_text()
        self.assertNotIn("private-example-12345", log)
        self.assertEqual(log.count("data row"), 2000)
        self.assertIn("hello", self.call("run_command", command="echo hello")["output"])
        for args in ({}, {"command": "echo", "argv": ["echo"]}, {"argv": []},
                     {"argv": ["echo"], "timeout": 1801}, {"command": "echo", "timeout": False}):
            with self.assertRaises(ValueError):
                self.call("run_command", **args)

    @unittest.skipUnless(hasattr(os, "killpg"), "POSIX process groups")
    def test_process_group_exit_between_poll_and_probe(self):
        import signal
        from unittest.mock import Mock, call
        from oggi.agents.execution.executor import stop_process
        child = Mock(pid=123, returncode=None)
        child.poll.side_effect = [None, -signal.SIGTERM]
        with patch("os.killpg", side_effect=[None, PermissionError(), ProcessLookupError()]) as killpg:
            stop_process(child)
        self.assertEqual(killpg.call_args_list, [
            call(123, signal.SIGTERM), call(123, 0), call(123, 0)])
        child.wait.assert_called_once_with()
        with patch("os.killpg", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                stop_process(child)

    def test_command_timeout_and_cancellation(self):
        command = [sys.executable, "-c", "import time; time.sleep(30)"]
        result = self.call("run_command", argv=command, timeout=.2)
        self.assertTrue(result["timed_out"])
        self.assertEqual(result["status"], "failed")
        timer = threading.Timer(.2, self.cancel.set)
        timer.start()
        try:
            with self.assertRaises(InterruptedError):
                self.call("run_command", argv=command, timeout=5)
            with self.assertRaises(InterruptedError):
                self.call("write_file", path="stop.txt", content="stop")
        finally:
            timer.cancel()
        self.assertFalse((self.root / "stop.txt").exists())

    def test_timeout_stops_child_process(self):
        child = "import time, pathlib; time.sleep(1.3); pathlib.Path('escaped').touch()"
        main = ("import sys, subprocess, time; subprocess.Popen([sys.executable, '-c', " + repr(child) +
                "]); print('started', flush=True); time.sleep(30)")
        result = self.call("run_command", argv=[sys.executable, "-c", main], timeout=1)
        self.assertTrue(result["timed_out"])
        self.assertIn("started", result["output"])
        time.sleep(1.5)
        self.assertFalse((self.root / "escaped").exists())

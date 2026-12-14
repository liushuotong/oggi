import os
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.llm.provider import completion


class RunLifecycleTests(unittest.TestCase):
    def test_switch_workspace_keeps_conversation_and_isolates_relative_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root / "Plant data 水稻"
            folder.mkdir()
            (root / "toy.fa").write_text(">old\nAAA\n")
            (folder / "toy.fa").write_text(">new\nCCC\n")
            seen = []
            s = Session(root, lambda name, data: seen.append((name, data)), mode="chatgpt")
            s.model = "test-model"
            s.model_efforts[s.effort_key()] = "high"
            s.turn("/add mafft toy.fa > aligned.fa")
            draft = s.steps.copy()
            s.review_id = "old"
            history = list(s.history)
            context = s.model_context
            cwd = Path.cwd()
            s.turn('/cd "Plant data 水稻"')
            self.assertEqual((s.workspace, s.mode, s.model, s.effort), (folder, "chatgpt", "test-model", "high"))
            self.assertIs(s.model_context, context)
            self.assertEqual(s.history, history)
            self.assertEqual((s.steps, s.review_id, s.result), ([], None, None))
            s.turn("/workspace")
            self.assertEqual(seen[-1][0], "workspace_open")
            self.assertEqual(seen[-1][1]["recent"][0], str(root))
            s.turn("/pwd")
            self.assertEqual(seen[-1][1]["item"]["text"], str(folder))
            s.turn("/add mafft toy.fa > aligned.fa")
            with patch("oggi.agents.tools.registry.command", return_value=["/bin/cat", "toy.fa"]), \
                    patch("oggi.agents.agents.interpretation.interpret"):
                s.turn("/run")
            self.assertEqual((folder / "aligned.fa").read_text(), ">new\nCCC\n")
            self.assertFalse((root / "aligned.fa").exists())
            s.turn("/save")
            self.assertTrue((folder / ".oggi/session.json").exists())
            self.assertFalse((root / ".oggi").exists())
            s.turn("/cd -")
            self.assertEqual((s.workspace, s.steps, s.review_id, s.result), (root, draft, None, None))
            s.turn("/cd -")
            self.assertEqual(s.result["status"], "completed")
            s.turn("/cd ..")
            self.assertEqual(s.workspace, root)
            self.assertEqual(Path.cwd(), cwd)

    def test_workspace_failures_keep_current_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "file").touch()
            s = Session(root, lambda *_: None)
            s.review_id = "existing"
            for command in ("/cd missing", "/cd file", "/cd -"):
                with self.assertRaises(ValueError):
                    s.turn(command)
            s.run_state = ("run", "running")
            with self.assertRaisesRegex(ValueError, "current run"):
                s.turn("/cd ..")
            self.assertEqual((s.workspace, s.review_id, s.workspace_states), (root, "existing", {}))

    def test_workspace_label_uses_native_paths(self):
        home = Path.home()
        for workspace, display in [(home, "~"), (home / "test data" / "oggi", str(Path("~", "test data", "oggi"))),
                                   (home.parent, str(home.parent))]:
            seen = []
            session = Session(workspace, lambda name, data: seen.append(data))
            session.snapshot()
            self.assertEqual(seen[-1]["session"]["name"], display)

    def test_snapshot_tracks_manifest_during_and_after_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "toy.fa").write_text(">x\nAAA\n")
            seen = []
            session = Session(workspace, lambda name, p: seen.append((name, p)))
            with patch("oggi.agents.tools.registry.command", return_value=["/bin/cat", "toy.fa"]):
                session.turn("/add mafft toy.fa > aligned.fa")
                session.turn("/run")
            current = Path(session.result["manifest"])
            session.snapshot()
            states = [(p.get("selected_run_id"), p.get("run_status")) for e, p in seen if e == "state_snapshot"]
            self.assertIn((current.parent.name, "running"), states)
            self.assertIn("running", [i["status"] for e, p in seen if e == "state_snapshot"
                                      for i in p["planbox"]["items"]])
            self.assertEqual(states[-1], (current.parent.name, "completed"))
            session.turn("/add blastp -query missing -subject missing -out unused")
            session.turn("/run")
            session.snapshot()
            self.assertEqual(seen[-1][1]["run_status"], "blocked")
            self.assertEqual(seen[-1][1]["planbox"]["items"][0]["status"], "blocked")
            self.assertNotEqual(seen[-1][1]["selected_run_id"], current.parent.name)

    def test_api_cancel_disconnects_before_headers(self):
        connected, closed, release, cancelled = [threading.Event() for _ in range(4)]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                connected.set()
                self.connection.settimeout(3)
                if self.connection.recv(1) == b'':
                    closed.set()
                release.wait(2)
            def log_message(self, *args):
                pass
        with tempfile.TemporaryDirectory() as config, HTTPServer(('127.0.0.1', 0), Handler) as server, patch.dict(os.environ, {
                "XDG_CONFIG_HOME": config,
                "OPENAI_COMPATIBLE_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                "NO_PROXY":"127.0.0.1"}):
            listener = threading.Thread(target=server.handle_request, daemon=True)
            listener.start()
            errors = []
            def call():
                try:
                    completion("api", [], "test", cancelled)
                except Exception as e:
                    errors.append(e)
            worker = threading.Thread(target=call, daemon=True)
            worker.start()
            try:
                self.assertTrue(connected.wait(4))
                cancelled.set()
                worker.join(.8)
                self.assertFalse(worker.is_alive())
                self.assertIsInstance(errors[0], InterruptedError)
                self.assertTrue(closed.wait(.8))
            finally:
                cancelled.set()
                release.set()
                listener.join(4)
                worker.join(2)

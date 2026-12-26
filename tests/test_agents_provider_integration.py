"""Regression checks at the boundary between account routes and upstream API profiles."""
import io
import json
import os
import tempfile
import sys
import threading
import time
import unittest
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from oggi.agents.agents.conversation import Session
from oggi.agents.llm import http_worker, model_selection, pi, provider, settings


class RouteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {"XDG_CONFIG_HOME": folder.name, "XDG_STATE_HOME": folder.name,
                                      "no_proxy": "127.0.0.1"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.events = []

    def session(self, mode=None):
        return Session(self.root, lambda event, data: self.events.append((event, data)), mode=mode)

    def test_startup_priority_and_picker(self):
        with patch("oggi.agents.llm.chatgpt_auth.has_connection", return_value=True):
            self.assertEqual(self.session().mode, "chatgpt")
            with patch.object(pi, "catalog", return_value={"google": {"models": ["gem"], "label": "Google"}}):
                settings.save("", "gem", "pi-private", "pi:google")
                s = self.session()
                self.assertEqual((s.mode, s.api["provider"], s.model), ("api", "pi:google", "gem"))
                s.turn("/model")
                self.assertTrue(self.events[-1][1]["model_only"])
                s.turn("/provider chatgpt")
                s.turn("/model account-model")
                s.turn("/api")
                form = self.events[-1][1]
                self.assertEqual(form["profiles"]["pi:google"]["model"], "gem")
                self.assertNotIn("pi-private", json.dumps(self.events))
                self.assertEqual(s.mode, "chatgpt")
            with patch.dict(os.environ, {"OGGI_AGENT_PROVIDER": "codex"}):
                self.assertEqual(self.session().mode, "codex")
                self.assertEqual(self.session("chatgpt").mode, "chatgpt")

    def test_model_menu_switches_from_api_to_chatgpt_and_back_without_rewriting_keys(self):
        settings.save("https://example.test/v1", "custom", "private-key")
        paths = [settings.config_path(), settings.config_path().with_name("api-active.json")]
        originals = [path.read_bytes() for path in paths]
        catalog = {"account-model": {"label": "Account model", "levels": ["default", "high"]}}
        with patch("oggi.agents.llm.chatgpt_auth.has_connection", return_value=True), \
                patch("oggi.agents.llm.chatgpt.model_catalog", return_value=catalog) as fetch:
            session = self.session()
            session.turn("/model")
            self.assertEqual(self.events[-1][1]["order"], ["chatgpt", "openai"])
            fetch.assert_not_called()
            self.assertEqual(session.mode, "api")
            session.chatgpt_models(refresh=True)
            with self.assertRaisesRegex(ValueError, "current ChatGPT"):
                session.use_chatgpt_model("not-listed")
            self.assertEqual((session.mode, session.model), ("api", "custom"))
            session.use_chatgpt_model("account-model")
            self.assertEqual((session.mode, session.model), ("chatgpt", "account-model"))
            session.turn("/model")
            profiles = self.events[-1][1]["profiles"]
            self.assertEqual(profiles["openai"]["model"], "custom")
            self.assertEqual(profiles["chatgpt"]["model"], "account-model")
            self.assertEqual([path.read_bytes() for path in paths], originals)
            session.use_api(model_selection.activate("openai", "custom"))
            self.assertEqual((session.mode, session.model), ("api", "custom"))
            self.assertNotIn("private-key", json.dumps(self.events))

    def test_switch_preserves_draft_and_private_models_and_clears_history(self):
        s = self.session("codex")
        s.turn("/model local-model")
        s.turn("/add mafft --auto toy.fa > aligned.fa")
        draft = s.steps.copy()
        profile = settings.save("https://example.test/v1", "remote", "api-private")
        s.history.append({"role": "user", "content": "old account"})
        s.use_api(profile)
        self.assertEqual((s.mode, s.model, s.steps, s.history), ("api", "remote", draft, []))
        s.history.append({"role": "user", "content": "old endpoint"})
        s.use_api(settings.save("https://example.test/v2", "remote", "other-private"))
        self.assertEqual(s.history, [])
        s.turn("/provider codex")
        self.assertEqual(s.model, "local-model")
        self.assertNotIn("api-private", json.dumps(self.events))

    def test_pi_uses_only_selected_profile_and_never_falls_back(self):
        with patch.object(pi, "catalog", return_value={"groq": {"models": ["fixture"]}}):
            api = settings.save("", "fixture", "pi-only", "pi:groq")
        settings.save("https://example.test/v1", "api-only-model", "api-only-key")
        s = self.session("chatgpt")
        with patch.object(provider, "_post_json", side_effect=AssertionError("fallback")), \
                patch.object(pi, "request", return_value={"text": '{"action":"reply","text":"ok"}'}) as req:
            s.use_api(model_selection.activate(api["provider"], api["model"]))
            s.turn("hello")
            payload = req.call_args.args[0]
            self.assertEqual((payload["provider"], payload["key"], payload["model"]), ("groq", "pi-only", "fixture"))
            self.assertNotIn("api-only-key", json.dumps(payload))
            req.side_effect = RuntimeError("Provider request failed")
            with self.assertRaisesRegex(RuntimeError, "request failed"):
                s.turn("again")

    def test_redirect_does_not_forward_prompt_or_credentials(self):
        requests = []

        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                # Finish reading the POST before closing the connection. Unread
                # request data can cause a reset instead of a clean end of response.
                self.rfile.read(int(self.headers["Content-Length"]))
                requests.append(self.path)
                self.send_response(307)
                self.send_header("Location", "/other")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_GET(self):
                requests.append(self.path)
                self.send_error(405)

            def log_message(self, *args): pass

        with HTTPServer(("127.0.0.1", 0), Redirect) as server:
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                for kind in ("openai", "anthropic"):
                    profile = settings.validate(f"http://127.0.0.1:{server.server_port}/v1", "m", "private", kind)
                    with self.assertRaisesRegex(RuntimeError, "HTTP 307"):
                        provider.complete(profile, "m", [{"role": "system", "content": "private prompt"}])
            finally:
                server.shutdown()
                t.join()
        self.assertEqual(requests, ["/v1/chat/completions", "/v1/messages"])

    def test_http_error_status_survives_interrupted_body(self):
        request = dict(endpoint="http://localhost/", payload={}, api_key="", timeout=1)
        for status, failure in [(307, ConnectionResetError()), (429, IncompleteRead(b"")),
                                (503, ConnectionResetError())]:
            with self.subTest(status=status), io.BytesIO() as stream:
                error = HTTPError(request["endpoint"], status, "test", {"Retry-After": "5"}, stream)
                with patch.object(stream, "read", side_effect=failure) as read, \
                     patch("urllib.request.build_opener") as opener:
                    opener.return_value.open.side_effect = error
                    result = http_worker.request(request)
                    if status == 307:
                        read.assert_not_called()
                    else:
                        read.assert_called_once()
                self.assertEqual(result["status"], status)
                self.assertIn(f"HTTP {status}", result["error"])
                self.assertEqual(result["retry_after"], "5")
                self.assertEqual(result["body"], "")

    def test_anthropic_environment_does_not_override_existing_custom_endpoint(self):
        with patch.dict(os.environ, {"ANTHROPIC_MODEL": "claude"}), \
                patch("oggi.agents.llm.chatgpt_auth.has_connection", return_value=True):
            s = self.session()
            self.assertEqual((s.mode, s.api["provider"], s.model), ("api", "anthropic", "claude"))
            with patch.dict(os.environ, {"OPENAI_COMPATIBLE_BASE_URL": "https://example.test/v1",
                                         "OPENAI_COMPATIBLE_MODEL": "custom"}):
                self.assertEqual(self.session().api["provider"], "openai")

    def test_bridge_changes_account_route_only_after_successful_save_or_selection(self):
        from oggi.agents import tui_bridge
        settings.save("https://example.test/v1", "original", "private-key")
        for action, data in [("use_model", {"provider": "openai", "model": "second"}),
                             ("save_api", {"provider": "anthropic", "model": "second",
                                           "base_url": "https://example.test/v1", "api_key": "second-key"})]:
            cmds = [("refresh_state", {}), ("use_model", {"provider": "pi:missing", "model": "bad"}),
                    ("refresh_state", {}), (action, data), ("shutdown", {})]
            stdin = io.StringIO("".join(json.dumps({"command_type": k, "payload": v}) + "\n" for k, v in cmds))
            stdout = io.StringIO()
            args = ["bridge", "--startup-config", json.dumps({"workspace": str(self.root), "provider": "codex"})]
            with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout), patch.object(sys, "argv", args):
                tui_bridge.main()
            events = [json.loads(line) for line in stdout.getvalue().splitlines()]
            self.assertEqual(sum(e["event_type"] == "api_error" for e in events), 1)
            self.assertEqual(sum(e["event_type"] == "api_saved" for e in events), 1)
            labels = [e["payload"]["active_model_profile_id"] for e in events if e["event_type"] == "state_snapshot"]
            self.assertEqual(labels[:2], ["codex/default", "codex/default"])
            self.assertEqual(labels[-1], "api/" + ("anthropic/" if action == "save_api" else "") + "second")
            self.assertNotIn("private-key", stdout.getvalue())
            self.assertNotIn("second-key", stdout.getvalue())

    @unittest.skipUnless(os.name == "posix", "requires a POSIX executable fixture")
    def test_cancel_pi_in_flight(self):
        binary = self.root / "node"
        marker = self.root / "started"
        binary.write_text(f"#!{sys.executable}\nimport time\nopen({str(marker)!r}, 'w').close()\ntime.sleep(20)\n")
        binary.chmod(0o700)
        cancelled = threading.Event()
        outcome = []
        def run():
            try:
                pi.request({"action": "complete"}, 6, cancel=cancelled)
            except Exception as exc:
                outcome.append(exc)
        with patch.object(pi.shutil, "which", return_value=str(binary)):
            worker = threading.Thread(target=run)
            worker.start()
            try:
                until = time.monotonic() + 4
                while not marker.exists() and time.monotonic() < until:
                    time.sleep(.02)
                self.assertTrue(marker.exists())
            finally:
                cancelled.set()
                worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertIsInstance(outcome[0], InterruptedError)

    def test_account_routes_bind_consent_to_the_current_review(self):
        from oggi.agents.llm import codex_cli
        actions = {a["properties"]["action"]["enum"][0]: a
                   for a in codex_cli._schema()["properties"]["response"]["anyOf"]}
        for action in ("ask", "explain", "decline", "hold", "approve"):
            self.assertIn(action, actions)
        self.assertIn("review_id", actions["approve"]["required"])
        (self.root / "gff").mkdir()
        (self.root / "genomes").mkdir()
        for mode in ("codex", "chatgpt"):
            with self.subTest(mode=mode), patch("oggi.agents.llm.chatgpt.model_catalog",
                                               return_value={"fixture": {"levels": ["default"]}}):
                session = self.session(mode)
                session.turn("/add reduce --gff-dir gff --genome-dir genomes -o out")
                old = session.review_id
                self.assertIsNotNone(old)
                session.turn("/provider api")
                session.turn("/provider " + mode)
                self.assertIsNone(session.review_id)
                session.turn("/plan")
                current = session.review_id
                self.assertNotEqual(current, old)
                with patch.object(provider, "completion") as transport, patch.object(session, "run_plan") as run:
                    transport.return_value = json.dumps({"action": "approve", "review_id": old})
                    session.turn("Use the earlier confirmation.")
                    run.assert_not_called()
                    self.assertEqual(transport.call_args.args[0], mode)
                    self.assertEqual(json.loads(transport.call_args.args[1][-1]["content"])["review_id"], current)
                    session.turn("/plan")
                    transport.return_value = json.dumps({"action": "approve", "review_id": session.review_id})
                    session.turn("Go ahead.")
                    run.assert_called_once_with()

    def test_sign_in_notices_are_displayed_only_locally(self):
        s = self.session("chatgpt")
        def login(kind, notify, cancel):
            notify("private authorization URL")
            return "private account description"
        with patch("oggi.agents.llm.chatgpt_auth.login", side_effect=login):
            s.turn("/login")
        with patch("oggi.agents.llm.chatgpt_auth.account", return_value="private account identifier"):
            s.turn("/account")
        for value in ("private authorization URL", "private account description", "private account identifier"):
            self.assertIn(value, json.dumps(self.events))
            self.assertNotIn(value, json.dumps(s.history))

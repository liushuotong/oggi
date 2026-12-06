import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from oggi.agents.llm import model_selection, provider, settings


class ProviderTests(unittest.TestCase):
    def test_legacy_profile_switch_and_key_isolation(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}), \
                patch.object(settings.pi, "catalog", return_value={"google": {"label": "Google", "models": ["test"]}}):
            path = settings.config_path()
            path.parent.mkdir()
            path.write_text(json.dumps({"base_url": "https://first.test/v1", "model": "old", "api_key": "first-secret"}))
            self.assertEqual(settings.load()["provider"], "openai")
            settings.save("", "test", "second-secret", "pi:google")
            self.assertEqual(settings.load()["provider"], "pi:google")
            public = json.dumps(settings.form("pi:google", "test"))
            self.assertNotIn("first-secret", public)
            self.assertNotIn("second-secret", public)
            with self.assertRaisesRegex(ValueError, "endpoint changed"):
                settings.save("https://other.test/v1", "next", None)
            settings.save("https://first.test/v1", "next", None)
            self.assertEqual(settings.load()["api_key"], "first-secret")
            self.assertEqual(settings.load("pi:google")["api_key"], "second-secret")
            settings.save("https://first.test/v1", "next", "")
            self.assertEqual(settings.load()["api_key"], "")

    def test_model_picker_reuses_profiles_without_loading_catalog_or_rewriting_keys(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}, clear=True), \
                patch.object(settings.pi, "catalog", side_effect=AssertionError("loaded full catalog")):
            self.assertEqual(model_selection.menu("openai", "")["order"], [])
            settings.save("https://one.test/v1", "original", "private-one")
            settings.save("https://two.test/v1", "claude", "private-two", "anthropic")
            original = settings.config_path().read_bytes()
            picker = model_selection.menu("anthropic", "claude")
            self.assertEqual(picker["order"], ["openai", "anthropic"])
            self.assertNotIn("private-", json.dumps(picker))
            self.assertNotIn("one.test", json.dumps(picker))
            selected = model_selection.activate("openai", "second")
            self.assertEqual(selected["api_key"], "private-one")
            self.assertEqual(settings.load(), selected)
            self.assertEqual(settings.config_path().read_bytes(), original)
            self.assertEqual(settings.load("anthropic")["api_key"], "private-two")
            self.assertNotIn("private-", settings.config_path().with_name("api-active.json").read_text())
            with self.assertRaisesRegex(ValueError, "/api"):
                model_selection.activate("pi:deepseek", "unknown")
            self.assertEqual(settings.load(), selected)

    def test_deepseek_discovers_models_and_reuses_saved_key_without_pi(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}), \
                patch.object(model_selection, "endpoint_models", return_value=["other", "deepseek-flash"]) as fetch, \
                patch.object(settings.pi, "catalog", side_effect=RuntimeError("no pi")):
            self.assertIn(settings.DEEPSEEK, settings.form("openai", "")["order"])
            saved = settings.save("", "", "private", settings.DEEPSEEK)
            self.assertEqual(saved["model"], "deepseek-flash")
            self.assertEqual(fetch.call_args.args[0]["api_key"], "private")
            self.assertEqual(model_selection.list_models(settings.DEEPSEEK), ["other", "deepseek-flash"])
            self.assertEqual(model_selection.activate(settings.DEEPSEEK, "other")["model"], "other")
            fetch.return_value = ["other"]
            saved = settings.save("", "retired", None, settings.DEEPSEEK)
            self.assertEqual(saved["model"], "other")
            self.assertEqual(settings.load()["api_key"], "private")
            fetch.side_effect = ValueError("HTTP 401")
            with self.assertRaisesRegex(ValueError, "401"):
                settings.save("", "", "wrong", settings.DEEPSEEK)
            self.assertEqual(settings.load(), saved)

    def test_anthropic_native_http(self):
        received = []
        class Endpoint(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append((self.path, self.headers, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"content": [{"type": "thinking", "thinking": "ignored"},
                    {"type": "text", "text": '```json\n{"action":"reply","text":"ok"}\n```'}]}).encode())

            def log_message(self, *args):
                pass
        with HTTPServer(("127.0.0.1", 0), Endpoint) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            api = settings.validate(f"http://127.0.0.1:{server.server_port}", "test", "local-secret", "anthropic")
            with patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
                reply = provider.complete(api, "test", [{"role": "system", "content": "rules"},
                                                       {"role": "user", "content": "hello"}])
            thread.join(5)
        path, headers, body = received[0]
        self.assertEqual(path, "/v1/messages")
        self.assertEqual(headers["x-api-key"], "local-secret")
        self.assertEqual(headers["anthropic-version"], "2023-06-01")
        self.assertNotIn("Authorization", headers)
        self.assertEqual(body["system"], "rules")
        self.assertEqual(body["messages"], [{"role": "user", "content": "hello"}])
        self.assertEqual(json.loads(reply)["text"], "ok")

    def test_effort_menu_and_restart_preserve_model_and_key(self):
        from pathlib import Path
        from oggi.agents.agents.conversation import Session

        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"XDG_CONFIG_HOME": directory}), \
                patch.object(model_selection, "endpoint_models", return_value=["flash", "pro"]):
            profile = settings.save("", "flash", "secret", settings.DEEPSEEK)
            path = settings.config_path().with_name(settings.profile_file(profile["provider"]))
            original = path.read_bytes()
            events = []
            session = Session(Path(directory), lambda kind, data: events.append((kind, data)))
            session.turn("/effort")
            menu = events[-1][1]["completion"]
            self.assertEqual([item["usage"] for item in menu["items"]], [
                "/effort off", "/effort low", "/effort high", "/effort max"])
            session.turn("/effort high")
            session.turn("/model pro")
            with self.assertRaises(ValueError):
                session.turn("/effort invalid")
            restored = Session(Path(directory), lambda *_: None)
            self.assertEqual((restored.model, restored.effort), ("pro", "high"))
            self.assertEqual(original, path.read_bytes())

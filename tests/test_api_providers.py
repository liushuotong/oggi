import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from oggi.agents.llm import provider, settings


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

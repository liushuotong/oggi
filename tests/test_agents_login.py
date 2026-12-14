"""Terminal agent model selection and authentication, without real credentials."""
import json
import base64
import hashlib
import http.client
import io
import os
import tempfile
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit
from unittest.mock import patch

from oggi.agents.agents.conversation import Session


class AgentLoginTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = []
        self.env = patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "config"),
                                           "OGGI_AGENT_PROVIDER": "api"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def session(self):
        return Session(self.root, lambda kind, payload: self.events.append((kind, payload)))

    def save_test_connection(self, *, expires=None):
        private = self.root / "config" / "oggi" / "agents"
        private.mkdir(parents=True, mode=0o700)
        saved = private / "chatgpt.json"
        saved.write_text(json.dumps({"host": "test", "active": "test-app", "profiles": [{
            "number": 1, "client": "test-app", "access_token": "test-only", "refresh_token": "test-refresh",
            "scopes": ["chatgpt.tokens.use.direct"], "expires": expires if expires is not None else time.time()+2000}]}))
        saved.chmod(0o600)
        return saved

    def test_explicit_api_uses_original_endpoint_model_and_key(self):
        seen = []

        class Service(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, self.headers.get("Authorization"),
                             json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": json.dumps(
                    {"action": "reply", "text": "API replied"})}}]}).encode())

            def log_message(self, *args): pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Service) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            with patch.dict(os.environ, {"OPENAI_COMPATIBLE_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                                         "OPENAI_COMPATIBLE_MODEL": "existing-model",
                                         "OPENAI_COMPATIBLE_API_KEY": "test-only"}):
                session = self.session()
                session.turn("/provider api")
                session.turn("test")
        self.assertEqual(seen[0][:2], ("/v1/chat/completions", "Bearer test-only"))
        self.assertEqual(seen[0][2]["model"], "existing-model")
        self.assertEqual(self.events[-1][1]["item"]["text"], "API replied")

    def test_browser_sign_in_authorizes_only_oggi_and_survives_restart(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), kid="test", alg="RS256")
        registration = "oaiapp_example"
        browser = {}

        def open_browser(url, *args, **kwargs):
            parts = urlsplit(url)
            self.assertEqual(parts.hostname, "auth.openai.com")
            browser.update({k: v[0] for k, v in parse_qs(parts.query).items()})
            self.assertEqual(browser["client_id"], "dynamic_agent_client")
            self.assertIn("oggi", browser["agent_name_hint"].lower())
            def approve():
                dest = urlsplit(browser["redirect_uri"])
                conn = http.client.HTTPConnection(dest.hostname, dest.port, timeout=4)
                conn.request("GET", dest.path + "?" + urlencode({"state": browser["state"],
                              "code": "fake-code", "client_id": registration}))
                conn.getresponse().read()
                conn.close()
            Thread(target=approve, daemon=True).start()
            return True

        def open_https(opener, req, *args, **kwargs):
            if req.full_url.endswith("/.well-known/jwks.json"):
                data = {"keys": [jwk]}
            elif req.full_url.endswith("/oauth/token"):
                fields = parse_qs(req.data.decode())
                self.assertEqual(fields["client_id"], [registration])
                verifier = fields["code_verifier"][0].encode()
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest()).decode().rstrip("=")
                self.assertEqual(challenge, browser["code_challenge"])
                claims = {"iss": "https://auth.openai.com", "aud": registration, "sub": "person-1",
                          "exp": int(time.time()) + 1000, "nonce": browser["nonce"]}
                data = {"id_token": jwt.encode(claims, key, algorithm="RS256", headers={"kid":"test"}),
                        "access_token":"test-access", "refresh_token":"test-refresh", "expires_in": 3600,
                        "scope":"openid offline_access chatgpt.tokens.use.direct"}
            else:
                self.fail(f"Unexpected destination {req.full_url}")
            return io.BytesIO(json.dumps(data).encode())

        with patch("webbrowser.open", open_browser), patch("urllib.request.OpenerDirector.open", open_https):
            self.session().turn("/login")
            self.session().turn("/account")
        transcript = str(self.events)
        self.assertIn("Account 1", transcript)
        self.assertNotIn("test-access", transcript)
        self.assertNotIn("test-refresh", transcript)
        self.assertEqual((self.root/"config/oggi/agents/chatgpt.json").stat().st_mode & 0o777, 0o600)

    def test_identity_allows_small_clock_skew_but_rejects_expiry_and_wrong_nonce(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from oggi.agents.llm import chatgpt_auth as auth
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = dict(json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), kid="test", alg="RS256")
        now = int(time.time())

        def verify(**changes):
            claims = {"iss": auth.ISSUER, "aud": "app", "sub": "person-1", "nonce": "expected",
                      "iat": now + 5, "exp": now + 300, **changes}
            token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})
            with patch.object(auth, "open_request", return_value=io.BytesIO(json.dumps({"keys": [jwk]}).encode())):
                return auth._identity(token, "app", "expected")

        self.assertEqual(verify()["sub"], "person-1")
        with self.assertRaisesRegex(ValueError, "system clock"):
            verify(iat=now + 120)
        with self.assertRaisesRegex(ValueError, "Could not verify"):
            verify(iat=now - 60, exp=now - 1)
        with self.assertRaisesRegex(ValueError, "Could not verify"):
            verify(nonce="stale")

    def test_chatgpt_picker_and_effort_reach_responses(self):
        self.save_test_connection()
        sent = []
        catalog = {"models": [
            {"slug": "first", "visibility": "list", "display_name": "First model",
             "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
            {"slug": "hidden", "visibility": "hide"},
            {"slug": "second", "visibility": "list", "supported_reasoning_levels": ["low", "max"]}]}

        def service(opener, req, *args, **kwargs):
            if req.full_url == "https://api.openai.com/v1/models":
                return io.BytesIO(json.dumps(catalog).encode())
            self.assertEqual(req.full_url, "https://api.openai.com/v1/responses")
            sent.append(json.loads(req.data))
            return io.BytesIO(b'data: {"type":"response.output_text.delta","delta":"ok"}\n\n'
                              b'data: {"type":"response.completed","response":{"status":"completed",'
                              b'"usage":{"input_tokens":80,"input_tokens_details":{"cached_tokens":24}}}}\n\n')

        def menu(command):
            session.turn(command)
            event, payload = self.events[-1]
            self.assertEqual(event, "command_palette_update")
            return payload["completion"]

        with patch("urllib.request.OpenerDirector.open", service):
            session = self.session()
            session.turn("/provider chatgpt")
            session.api["provider"] = "pi:deepseek"
            self.assertEqual([i["usage"] for i in menu("/effort")["items"]],
                             ["/effort default", "/effort low", "/effort high"])
            session.turn("/effort high")
            session.turn("/model")
            self.assertEqual(self.events[-1][1]["provider"], "chatgpt")
            models = session.chatgpt_models(refresh=True)
            self.assertEqual(list(models), ["first", "second"])
            self.assertEqual(models["first"]["label"], "First model")
            session.use_chatgpt_model("second")
            self.assertEqual(session.effort, "default")
            with self.assertRaisesRegex(ValueError, "Available"):
                session.turn("/effort high")
            session.turn(menu("/effort")["items"][-1]["insert_text"])
            self.assertEqual(menu("/effort")["selected_index"], 2)
            session.turn("hello")
            self.assertEqual(sent[-1]["model"], "second")
            self.assertEqual(sent[-1]["reasoning"], {"effort": "max"})
            self.assertEqual(session.model_context.last_usage, (24, 56))
            session.turn("/effort default")
            session.turn("again")
            self.assertNotIn("reasoning", sent[-1])
            session.turn("/model first")
            self.assertEqual(session.effort, "high")
            session.turn("/provider api")
            self.assertEqual(session.deepseek_effort, "high")

    def test_oggi_plan_uses_streamed_responses_and_requires_completion(self):
        self.save_test_connection()
        complete = True
        def open_https(opener, req, *args, **kwargs):
            self.assertEqual(req.full_url, "https://api.openai.com/v1/responses")
            self.assertEqual(req.get_header("Authorization"), "Bearer test-only")
            data = json.loads(req.data)
            self.assertTrue(data["stream"])
            self.assertFalse(data["store"])
            self.assertNotIn("instructions", data)
            self.assertEqual(data["input"][0]["role"], "developer")
            self.assertTrue(data["prompt_cache_key"].startswith("oggi-"))
            self.assertTrue(all(m["role"] != "system" for m in data["input"]))
            delta = {"type":"response.output_text.delta", "delta":json.dumps({"action":"reply","text":"via OGGI"})}
            sse = "data: " + json.dumps(delta) + "\n\n"
            if complete:
                sse += 'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'
            return io.BytesIO(sse.encode())
        with patch("urllib.request.OpenerDirector.open", open_https):
            session = self.session()
            session.turn("/provider chatgpt")
            session.turn("/model eligible-model")
            session.turn("test")
            self.assertEqual(self.events[-1][1]["item"]["text"], "via OGGI")
            complete = False
            with self.assertRaisesRegex(ValueError, "complet"):
                session.turn("test again")

    def test_chatgpt_prefix_stays_stable_across_plan_workflow_and_chat(self):
        self.save_test_connection()
        sent = []
        def open_https(opener, req, *args, **kwargs):
            data = json.loads(req.data)
            sent.append(data)
            delta = {"type": "response.output_text.delta", "delta": json.dumps({"action": "reply", "text": "ok"})}
            sse = "data: " + json.dumps(delta) + "\n\n"
            sse += 'data: {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":100,"input_tokens_details":{"cached_tokens":64}}}}\n\n'
            return io.BytesIO(sse.encode())
        with patch("urllib.request.OpenerDirector.open", open_https):
            session = self.session()
            session.turn("/provider chatgpt")
            session.turn("/model eligible-model")
            session.turn("/plan Outline RBCS analysis")
            session.turn("/workflow Draft RBCS steps")
            session.turn("/plan off")
            session.turn("Summarize")
        self.assertEqual(len(sent), 3)
        self.assertEqual(len({d["input"][0]["content"] for d in sent}), 1)
        self.assertEqual(len({d["prompt_cache_key"] for d in sent}), 1)
        self.assertEqual([json.loads(d["input"][-1]["content"])["turn_mode"] for d in sent],
                         ["plan", "workflow", "chat"])

    def test_local_codex_login_uses_plan_without_api_keys_and_does_not_run_it(self):
        fake = self.root / "codex"
        fake.write_text("""#!/usr/bin/env python3
import json, os, sys
if 'login' in sys.argv:
    print('Logged in using ChatGPT', file=sys.stderr)
    sys.exit(0)
assert 'OPENAI_COMPATIBLE_API_KEY' not in os.environ and 'OPENAI_API_KEY' not in os.environ
assert '--ignore-user-config' in sys.argv and sys.argv[sys.argv.index('--sandbox')+1] == 'read-only'
assert 'toy.fa' in sys.stdin.read()
action = {'action':'plan','text':'review','steps':[{'tool':'mafft','args':['--auto','toy.fa'],
          'inputs':['toy.fa'],'outputs':[],'stdout':'aligned.fa'}]}
print(json.dumps({'response':action}))
""")
        fake.chmod(0o700)
        with patch.dict(os.environ, {"PATH": str(self.root)+os.pathsep+os.environ["PATH"],
                                     "OPENAI_COMPATIBLE_API_KEY": "api-only", "OPENAI_API_KEY": "must-not-be-used"}):
            session = self.session()
            session.turn("/login codex")
            session.turn("Align toy.fa")
            self.assertEqual(session.steps[0]["tool"], "mafft")
            self.assertFalse((self.root/"aligned.fa").exists())
            self.assertFalse((self.root/".oggi").exists())

    def test_cancelled_account_change_cannot_charge_the_api(self):
        statuses = []
        def browser(url):
            params = parse_qs(urlsplit(url).query)
            self.assertEqual(params["prompt"], ["select_account"])
            dest = urlsplit(params["redirect_uri"][0])
            def answer():
                for state in ("stale-callback", params["state"][0]):
                    conn = http.client.HTTPConnection(dest.hostname, dest.port, timeout=4)
                    conn.request("GET", dest.path + "?" + urlencode({"state":state, "error":"access_denied"}))
                    res = conn.getresponse()
                    statuses.append(res.status)
                    res.read()
                    conn.close()
            t = Thread(target=answer)
            t.start()
            self.addCleanup(t.join, 5)
            return True
        with patch("webbrowser.open", browser), patch("urllib.request.OpenerDirector.open",
                    side_effect=AssertionError("No token exchange or API request allowed")):
            session = self.session()
            with self.assertRaisesRegex(ValueError, "denied"):
                session.turn("/login new")
            with self.assertRaisesRegex(ValueError, "No authorized"):
                session.turn("Plan an alignment")
        self.assertIn(400, statuses)
        self.assertFalse(session.steps)

    def test_quota_error_is_not_retried_through_configured_api(self):
        self.save_test_connection()
        visited = []
        def quota(opener, req, *args, **kwargs):
            visited.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 429, "limited", {}, io.BytesIO(b""))
        with patch("urllib.request.OpenerDirector.open", quota), patch.dict(os.environ, {
                  "OPENAI_COMPATIBLE_BASE_URL":"http://127.0.0.1:1", "OPENAI_COMPATIBLE_MODEL":"api-model"}):
            s = self.session()
            s.turn("/provider chatgpt")
            s.turn("/model eligible")
            with self.assertRaisesRegex(ValueError, "429"):
                s.turn("Plan an alignment")
        self.assertEqual(visited, ["https://api.openai.com/v1/responses"])
        self.assertFalse(s.steps)

    def test_model_list_refreshes_the_selected_oggi_grant_and_logout_disconnects_it(self):
        self.save_test_connection(expires=0)
        refreshed = []
        def service(opener, req, *args, **kwargs):
            if req.full_url.endswith("/oauth/token"):
                refreshed.append(parse_qs(req.data.decode())["refresh_token"][0])
                return io.BytesIO(b'{"access_token":"renewed", "refresh_token":"rotated", "expires_in":3600}')
            if req.full_url.endswith("/oauth/revoke"):
                self.assertEqual(parse_qs(req.data.decode())["token"], ["rotated"])
                return io.BytesIO()
            self.assertEqual(req.full_url, "https://api.openai.com/v1/models")
            self.assertEqual(req.get_header("Authorization"), "Bearer renewed")
            return io.BytesIO(b'{"models":[{"slug":"eligible","visibility":"list"},{"slug":"internal","visibility":"hide"}]}')
        with patch("urllib.request.OpenerDirector.open", service):
            s = self.session()
            s.turn("/provider chatgpt")
            s.turn("/model list")
            self.assertEqual(self.events[-1][1]["item"]["text"], "eligible")
            s.turn("/model list")
            s.turn("/logout")
            with self.assertRaisesRegex(ValueError,"No authorized"):
                s.turn("Plan an alignment")
        self.assertEqual(refreshed, ["test-refresh"])

    def test_codex_api_key_login_is_not_accepted_as_a_subscription(self):
        fake = self.root/"codex"
        fake.write_text("#!/bin/sh\nif [ \"$1\" = login ]; then echo 'Logged in with an API key'; else exit 99; fi\n")
        fake.chmod(0o700)
        with patch.dict(os.environ, {"PATH": str(self.root)+os.pathsep+os.environ["PATH"]}):
            s = self.session()
            with self.assertRaisesRegex(ValueError, "local Codex ChatGPT login"):
                s.turn("/login codex")
            with self.assertRaisesRegex(ValueError, "local Codex ChatGPT login"):
                s.turn("Plan an alignment")

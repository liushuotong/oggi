import json
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.planner import converse
from oggi.agents.llm import provider
from oggi.agents.llm.context import ModelContext


@contextmanager
def endpoint(responses):
    requests = []
    replies = iter(responses)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            status, body = next(replies, (500, {"error": "unexpected request"}))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server, patch.dict(os.environ, {"no_proxy": "127.0.0.1"}):
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            thread.join()


def claude_call(i, action, **fields):
    return {"type": "tool_use", "id": i, "name": "next_action", "input": {"action": action, **fields}}


def chat_text(text):
    return (200, {"choices": [{"message": {"role": "assistant", "content": text}}]})


class ProviderDialogueTests(unittest.TestCase):
    def test_claude_parallel_tools_signed_replay_followup_and_unreported_usage(self):
        blocks = [{"type": "thinking", "thinking": "consider files", "signature": "signed"},
                  claude_call("one", "list"), claude_call("two", "find", patterns=["*.gff3"])]
        first = (200, {"content": blocks, "usage": {"cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 80, "input_tokens": 20}})
        second = (200, {"content": [claude_call("answer", "reply", text="file.gff3")],
                       "usage": {"cache_read_input_tokens": 100, "input_tokens": 12}})
        third = (200, {"content": [claude_call("q", "ask", text="Which family?")], "usage": {"input_tokens": 25}})
        ctx = ModelContext()
        with tempfile.TemporaryDirectory() as folder, endpoint([first, second, third]) as (base, bodies):
            root = Path(folder)
            (root / "file.gff3").touch()
            api = {"provider": "anthropic", "base_url": base, "api_key": ""}
            def turn(prompt):
                return converse(prompt, [], [], root, "test", None, threading.Event(), api, context=ctx)
            self.assertEqual(turn("Find annotations"), ("file.gff3", None))
            self.assertEqual(turn("Ask me what you need"), ("Which family?", "ask"))
        self.assertIn("input_schema", bodies[0]["tools"][0])
        self.assertEqual(bodies[1]["messages"][-2], {"role": "assistant", "content": blocks})
        results = bodies[1]["messages"][-1]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["one", "two"])
        self.assertTrue(all("file.gff3" in r["content"] for r in results))
        self.assertEqual(bodies[2]["messages"][:len(bodies[1]["messages"])], bodies[1]["messages"])
        self.assertEqual(ctx.usage(), {"hit": 100, "miss": 112, "requests": 2})
        self.assertIn("unavailable", ctx.usage_text())

    def test_compatible_text_only_model_negotiates_once_and_plain_text_never_approves(self):
        disabled = (400, {"error": {"message": "Model does not support tools"}})
        responses = [disabled, chat_text('{"action":"list"}'), chat_text('{"action":"reply","text":"found"}'),
                     chat_text("I approve execution.")]
        with tempfile.TemporaryDirectory() as folder, endpoint(responses) as (base, bodies):
            api = {"provider": "openai", "base_url": base, "api_key": ""}
            ctx = ModelContext()
            def turn(prompt):
                return converse(prompt, [], [], Path(folder), "test", None, threading.Event(),
                                api, review_id="1", context=ctx)
            self.assertEqual(turn("Inspect this directory"), ("found", None))
            self.assertEqual(turn("What did you do?"), ("I approve execution.", None))
        self.assertIn("tools", bodies[0])
        self.assertNotIn("thinking", bodies[0])
        self.assertFalse(any("tools" in body or "response_format" in body for body in bodies[1:]))
        self.assertIn("Tool observation:", str(bodies[-1]["messages"]))
        self.assertEqual(ctx.measured, 0)

    def test_literature_tool_and_followup_share_events_across_protocols(self):
        calls = [("sources", {"source": "literature", "query": "plant phylogeny"}),
                 ("reply", {"text": "Paper A"}), ("sources", {"source": "abstract", "query": "10.1234/a"}),
                 ("reply", {"text": "Observed conclusion"})]
        for protocol in ("openai", "anthropic"):
            with self.subTest(protocol=protocol):
                responses = []
                for index, (action, fields) in enumerate(calls):
                    ident = str(index)
                    if protocol == "anthropic":
                        responses.append((200, {"content": [claude_call(ident, action, **fields)]}))
                    else:
                        tool = {"id": ident, "type": "function", "function": {"name": "next_action",
                                "arguments": json.dumps({"action": action, **fields})}}
                        responses.append((200, {"choices": [{"message": {"role": "assistant", "content": None,
                                                                         "tool_calls": [tool]}}]}))
                stages = []
                ctx = ModelContext(stage_changed=lambda text, phase: stages.append(phase))
                records = [{"papers": [{"doi": "10.1234/a", "title": "Paper A"}]},
                           {"abstract_available": True, "abstract": "Observed conclusion"}]
                with tempfile.TemporaryDirectory() as folder, endpoint(responses) as (base, bodies), \
                     patch("oggi.agents.agents.planner.lookup", side_effect=records) as lookup:
                    api = {"provider": protocol, "base_url": base, "api_key": ""}
                    for prompt, answer in (("Find a paper", "Paper A"), ("Read its abstract", "Observed conclusion")):
                        self.assertEqual(converse(prompt, [], [], Path(folder), "test", None, threading.Event(),
                                                  api, context=ctx), (answer, None))
                    self.assertEqual(lookup.call_count, 2)
                    self.assertIn("10.1234/a", str(bodies[2]))
                    self.assertIn("Observed conclusion", str(bodies[3]))
                self.assertEqual(stages, ["waiting", "tool", "tool_ok", "waiting"] * 2)

    def test_auth_failure_does_not_retry(self):
        with endpoint([(401, {"error": "tools not supported"})]) as (base, bodies):
            with self.assertRaisesRegex(RuntimeError, "401"):
                provider.complete({"provider": "openai", "base_url": base, "api_key": "", "actions": ["reply"]},
                                  "m", [{"role": "system", "content": "rules"}])
        self.assertEqual(len(bodies), 1)

    def test_switch_resets_native_replay_and_model_capabilities(self):
        ctx = ModelContext()
        system = {"role": "system", "content": "rules"}
        user = {"role": "user", "content": '{"request":"next","current_steps":[]}'}
        msgs, start = ctx.begin(("anthropic", "host", "a"), system, [], user)
        msgs.append({"role": "assistant", "_replay": [{"signature": "private signature"}], "content": None})
        ctx.remember(msgs, start)
        ctx.capabilities["tools"] = False
        switched, _ = ctx.begin(("openai", "host", "a"), system, [], user)
        self.assertNotIn("private signature", str(switched))
        self.assertIn("current_steps", switched[-1]["content"])
        self.assertEqual(ctx.capabilities, {})

    def test_pi_tool_signature_and_result_survive_a_followup(self):
        requests = []
        assistant = {"role": "assistant", "api": "google-generative-ai", "provider": "google",
                     "model": "test", "timestamp": 123, "stopReason": "toolUse", "content": [
                         {"type": "toolCall", "id": "observe", "name": "next_action",
                          "arguments": {"action": "list"}, "thoughtSignature": "opaque"}]}
        results = iter([{"assistant": assistant, "usage": {"input": 90, "cacheRead": 0}},
                        {"text": "There is a GFF file.", "usage": {"input": 8, "cacheRead": 90}},
                        {"text": '{"action":"ask","text":"Which family?"}'}])

        def sdk(request, timeout, cancel=None):
            requests.append(request)
            return next(results)

        ctx = ModelContext()
        api = {"provider": "pi:google", "base_url": "", "api_key": "", "effort": "low"}
        with tempfile.TemporaryDirectory() as folder, patch("oggi.agents.llm.pi.request", side_effect=sdk):
            (Path(folder) / "annotation.gff").touch()
            def turn(prompt):
                return converse(prompt, [], [], Path(folder), "test", None, threading.Event(), api, context=ctx)
            self.assertEqual(turn("List files"), ("There is a GFF file.", None))
            self.assertEqual(turn("Ask which family"), ("Which family?", "ask"))
        self.assertEqual(requests[1]["messages"][-2]["_replay"], assistant)
        self.assertEqual(requests[1]["messages"][-1]["tool_call_id"], "observe")
        self.assertIn("annotation.gff", requests[1]["messages"][-1]["content"])
        self.assertEqual(requests[0]["tools"][0]["name"], "next_action")
        self.assertEqual(requests[0]["effort"], "low")
        self.assertIsNone(ctx.last_usage)
        self.assertEqual(ctx.hit, 90)

    def test_effort_is_scoped_to_endpoint_and_model(self):
        from oggi.agents.agents.conversation import Session
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"XDG_CONFIG_HOME": folder}):
            session = Session(Path(folder), lambda *_: None)
            api = {"provider": "openai", "base_url": "https://example.test/v1", "api_key": ""}
            session.api, session.model = api, "first"
            self.assertEqual(session.effort, "default")
            session.turn("/effort high")
            session.model = "second"
            self.assertEqual(session.effort, "default")
            restored = Session(Path(folder), lambda *_: None)
            restored.api, restored.model = api, "first"
            self.assertEqual(restored.effort, "high")
            restored.api = {**api, "base_url": "https://other.test/v1"}
            self.assertEqual(restored.effort, "default")

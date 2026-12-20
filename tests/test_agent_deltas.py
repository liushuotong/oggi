"""Provisional user-visible answer fragments; no external provider requests."""
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.llm import provider, settings
from oggi.agents.llm.deltas import AnswerStream


class AnswerDeltaTests(unittest.TestCase):
    def test_incremental_json_string_only(self):
        output = []
        text = '中文 "quoted"\n\\file 𠀀'
        stream = AnswerStream(output.append, ["reply"])
        for c in json.dumps({"action": "reply", "text": text, "extra": "hidden"}):
            stream.feed(c)
        self.assertEqual("".join(output), text)

    def test_no_protocol_or_tool_observations(self):
        for action in ("find", "approve", "plan", "list", "delegate", "workflow"):
            out = []
            AnswerStream(out.append, [action]).feed(json.dumps({"action": action, "text": "private"}))
            self.assertEqual(out, [])

    def test_stream_before_finish_then_one_canonical_reply(self):
        received = threading.Event()
        events = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()

                def send(choice):
                    self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n")
                    self.wfile.flush()

                def send_args(fragment, initial=False):
                    fn = {"arguments": fragment}
                    call = {"index": 0, "function": fn}
                    if initial:
                        call["id"] = "call"
                        fn["name"] = "next_action"
                    send({"delta": {"tool_calls": [call]}})

                send_args('{"action":"reply","text":"开始', True)
                if not received.wait(4):
                    return
                send_args(' reply"}')
                send({"delta": {}, "finish_reason": "tool_calls"})

        def emit(event, payload):
            events.append((event, payload))
            if event == "answer_delta":
                received.set()

        with tempfile.TemporaryDirectory() as folder, HTTPServer(("127.0.0.1", 0), Handler) as server:
            session = Session(Path(folder), emit, mode="api")
            session.api = {"provider": settings.DEEPSEEK, "api_key": "",
                           "base_url": f"http://127.0.0.1:{server.server_port}"}
            session.model = "test"
            server.timeout = 5
            worker = threading.Thread(target=server.handle_request)
            worker.start()
            try:
                session.converse("answer")
            finally:
                worker.join(6)
        self.assertEqual([p["text"] for k, p in events if k == "answer_delta"], ["开始", " reply"])
        self.assertEqual([p["item"]["text"] for k, p in events if k == "transcript_delta"], ["开始 reply"])
        self.assertEqual(session.history, [{"role": "assistant", "content": "开始 reply"}])

    def test_chatgpt_response_stream(self):
        parts = ['{"action":"reply","text":"a', 'b"}']
        events = [{"type": "response.output_text.delta", "delta": part} for part in parts]
        events.append({"type": "response.completed", "response": {"status": "completed"}})
        stream = io.BytesIO(b"".join(b"data: " + json.dumps(e).encode() + b"\n\n" for e in events))
        out = []
        with patch("oggi.agents.llm.chatgpt._open", return_value=stream):
            reply = provider.completion("chatgpt", [], "test", threading.Event(),
                                        api={"actions": ["reply"], "answer_delta": out.append})
        self.assertEqual(reply, "".join(parts))
        self.assertEqual(out, ["a", "b"])

    def test_subagent_and_cancelled_fragments_hidden(self):
        events = []

        def planner(*args, **kwargs):
            callback = args[7]["answer_delta"]
            worker = threading.Thread(target=callback, args=("child report",))
            worker.start()
            worker.join()
            callback("visible")
            args[6].set()
            callback("after cancel")
            return "", None

        with tempfile.TemporaryDirectory() as folder, patch("oggi.agents.agents.planner.converse", planner):
            session = Session(Path(folder), lambda k, v: events.append((k, v)), mode="api")
            session.model = "test"
            session.converse("answer")
        self.assertEqual([v["text"] for k, v in events if k == "answer_delta"], ["visible"])

    def test_explicit_stream_rejection_retries_without_stream(self):
        from urllib.error import HTTPError
        from oggi.agents.llm.http_worker import request
        error = HTTPError("http://localhost", 400, "unsupported", {}, io.BytesIO(b"streaming not supported"))
        with patch("urllib.request.build_opener") as opener:
            send = opener.return_value.open
            send.side_effect = [error, io.BytesIO(b'{"choices":[]}')]
            reply = request({"payload": {"stream": True, "stream_options": {"include_usage": True}},
                             "deltas": True, "api_key": "", "timeout": 2, "endpoint": "http://localhost"})
        self.assertEqual(json.loads(reply["response"]), {"choices": []})
        self.assertEqual(json.loads(send.call_args.args[0].data), {"stream": False})

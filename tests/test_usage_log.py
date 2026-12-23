"""Provider accounting with local fakes. No network or shared settings."""
from datetime import datetime
from io import BytesIO
import json
import os
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from oggi.agents.llm import chatgpt, provider, usage_log as log


class UsageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": temp.name, "XDG_CONFIG_HOME": temp.name, "HOME": temp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.session = SimpleNamespace(session_id="test-session")
        self.cancel = threading.Event()
        self.cancel.oggi_session_id = self.session.session_id
        self.api = {"base_url":"https://private.invalid/path", "api_key":"super-secret", "provider":"pi:deepseek"}
        self.messages = [{"role":"system","content":"private prompt"}]

    def call(self, **changes):
        return provider.completion("api", self.messages, "flash", self.cancel, api={**self.api, **changes})

    def test_chat_and_privacy(self):
        body = {"usage":{"prompt_cache_hit_tokens":24, "prompt_cache_miss_tokens":3, "completion_tokens":7},
                "choices":[{"message":{"content":"private response"}}]}
        with patch.object(provider, "_post_json", return_value=json.dumps(body)):
            self.call()
        data = log.report(self.session, "session")
        self.assertEqual(data["totals"]["input"], 27)
        self.assertEqual(data["totals"]["output"], 7)
        self.assertEqual(data["providers"][0]["cached"], 24)
        self.assertEqual(data["models"][0]["uncached"], 3)
        self.assertEqual(data["days"][0]["name"], data["recent"][0]["time"][:10])
        if os.name == "posix":
            self.assertEqual(log._file().stat().st_mode & 0o077, 0)
        raw = log._file().read_bytes()
        for text in ("test-session", "private", "super-secret", "prompt", "response"):
            self.assertNotIn(text.encode(), raw)

    def test_retries_failures_and_missing_counts(self):
        body = {"choices":[{"message":{"content":"ok"}}]}
        with patch.object(provider, "_post_json", side_effect=[provider.ToolsUnsupported(), json.dumps(body)]):
            self.call(actions=["reply"])
        with patch.object(provider, "_post_json", side_effect=RuntimeError("secret detail")):
            with self.assertRaises(RuntimeError):
                self.call()
        totals = log.report(self.session, "today")["totals"]
        self.assertEqual((totals["requests"],totals["success"],totals["reported"]), (3,1,0))
        self.assertIsNone(totals["input"])
        self.assertIsNone(totals["cached"])
        self.assertNotIn(b"secret detail", log._file().read_bytes())

    def test_stream_fallback_attempts_and_latency(self):
        with patch.object(log.time, "monotonic", side_effect=[1.0,1.5,1.6,2.6]):
            with log.attempt("codex","/local/path",{},self.cancel):
                log.retry()
                log.tokens(25,0,0)
        data = log.report(self.session,"all")
        self.assertEqual(data["totals"],dict(requests=2,success=1,input=25,output=0,cached=0,
                                             uncached=25,latency_ms=750,reported=1))
        self.assertEqual(data["models"][0]["name"], "unknown")
        self.assertNotIn(b"/local/path",log._file().read_bytes())

    def test_anthropic_pi_and_chatgpt(self):
        anth = {"usage":{"input_tokens":10,"cache_creation_input_tokens":5,
                         "cache_read_input_tokens":2,"output_tokens":9},
                "content":[{"type":"text","text":"ok"}]}
        with patch.object(provider, "_post_json", return_value=json.dumps(anth)):
            self.call(provider="anthropic")
        with patch("oggi.agents.llm.pi.request", return_value={"usage":{"input":4,"output":2},"text":"ok"}):
            self.call(provider="pi:google")
        response = {"type":"response.completed","response":{"status":"completed",
                    "usage":{"input_tokens":10,"output_tokens":3,"input_tokens_details":{"cached_tokens":7}},
                    "output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]}}
        with patch.object(chatgpt,"_open",return_value=BytesIO(("data: "+json.dumps(response)+"\n\n").encode())):
            provider.completion("chatgpt",self.messages,"test",self.cancel)
        data = log.report(self.session,"30")
        self.assertEqual(data["totals"]["input"],31)
        self.assertEqual(data["totals"]["output"],14)
        self.assertEqual(data["totals"]["cached"],9)
        self.assertIsNone(next(row["cached"] for row in data["providers"] if row["name"]=="pi:google"))

    def test_windows_and_session_scope(self):
        self.assertEqual(log.report(self.session,"all")["totals"]["requests"],0)
        self.assertFalse(log._file().exists())
        with log.attempt("test","m",{},threading.Event()):
            pass
        self.assertFalse(log._file().exists())
        for day in [1,10,23,24,30]:
            with patch.object(log, "_now", return_value=datetime(2026,10,day,tzinfo=log._ZONE)):
                with log.attempt("test","m",{"session_id":"other" if day==30 else "test-session"},None):
                    pass
        with patch.object(log, "_now", return_value=datetime(2026,10,30,22,tzinfo=log._ZONE)):
            self.assertEqual([log.report(self.session,name)["totals"]["requests"]
                              for name in ["session","today","7","30","all"]], [4,1,2,5,5])

    def test_failed_storage_never_overrides_reply(self):
        with patch.object(log,"_file",side_effect=OSError("disk")), \
                patch("oggi.agents.llm.codex_cli.completion",return_value="reply"):
            self.assertEqual(provider.completion("codex",self.messages,"test",self.cancel),"reply")

    def test_codex_cli_events_exclude_internal_items(self):
        from oggi.agents.llm.codex_cli import _event_answer
        rows = [
            {"type":"item.completed","item":{"type":"reasoning","text":"private"}},
            {"type":"item.completed","item":{"type":"agent_message","text":json.dumps(
                {"response":{"action":"reply","text":"ok"}})}},
            {"type":"turn.completed","usage":{"input_tokens":203,"cached_input_tokens":120,"output_tokens":10}},
        ]
        with log.attempt("codex","default",{},self.cancel):
            result = _event_answer("\n".join(map(json.dumps,rows)))
        self.assertEqual(result,{"action":"reply","text":"ok"})
        self.assertEqual(log.report(self.session,"session")["totals"]["uncached"],83)
        self.assertNotIn(b"private",log._file().read_bytes())

    def test_dashboard_filters_and_calendar(self):
        now = datetime(2026, 12, 22, 11, tzinfo=log._ZONE)
        with patch.object(log, "_now", return_value=now):
            for day, name, model in [(17,"a","m"),(18,"a","m"),(18,"b","n"),(19,"a","k")]:
                with patch.object(log, "_now", return_value=now.replace(day=day)):
                    with log.attempt(name,model,{},self.cancel):
                        log.tokens(5,2,3)
            result=log.report(self.session,json.dumps({"period":"dates","from":"2026-12-18",
                       "to":"2026-12-18","provider":"a","model":"m"}))
            self.assertEqual(result["calendar"][-1],"2026-12-22")
            self.assertEqual(len(result["calendar"]),366)
            self.assertEqual(result["model_names"],["k","m"])
            self.assertEqual(result["provider_names"],["a","b"])
            self.assertEqual(len(result["heatmap"]),2)
            self.assertEqual(len(result["days"]),1)
            self.assertEqual(result["totals"]["input"]+result["totals"]["output"],7)
            self.assertEqual(result["totals"]["requests"],1)

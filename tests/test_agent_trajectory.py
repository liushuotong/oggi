"""Trajectory ledger, compaction edge cases and cache accounting."""
import copy
import json
import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import checkpoint, desktop_info
from oggi.agents.agents.conversation import Session
from oggi.agents.agents.subagents import collect_reports
from oggi.agents.llm import provider, usage_log
from oggi.agents.llm.context import ModelContext, ToolReply


class TrajectoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        env = patch.dict(os.environ, {"HOME": folder.name, "XDG_CONFIG_HOME": folder.name,
                                      "XDG_STATE_HOME": folder.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.events = []
        self.session = Session(self.root, lambda *a: self.events.append(a), mode="api")
        self.session.api = dict(provider="openai", base_url="http://localhost/v1",
                                model="local", api_key="private-key-value")
        self.session.model = "local"

    def turn(self, text, answer):
        with patch.object(provider, "completion", return_value=answer) as call:
            self.session.turn(text)
        return call

    def test_turn_tool_request_and_compaction_records_survive_restore(self):
        s = self.session
        s.desktop_activity = True
        s.model_context.trim_at = 40000
        answer = ToolReply([{"id": "final", "function": {"arguments":
                            json.dumps({"action": "reply", "text": "Clear answer"})}}],
                           reasoning_content="Explain the check. " + "x" * 50000)
        self.turn("First question", answer)
        trace = s.trace
        self.assertEqual(trace[0]["kind"], "user")
        self.assertEqual(trace[0]["text"], "First question")
        self.assertEqual(trace[0]["turn"], 1)
        self.assertIn("assistant", [row["kind"] for row in trace])
        self.assertEqual([row["kind"] for row in trace if row["kind"] == "compaction"],
                         ["compaction"])
        record = next(row for row in trace if row["kind"] == "compaction")
        self.assertTrue(record["automatic"])
        self.assertIn(record["method"], ("model", "local"))
        self.assertGreater(record["before"], record["after"])

        options = {}
        s.attach_activity(options, "local")
        options["model_activity"]("Thinking about the check.")
        options["activity_end"]()
        self.assertIn("thinking", [row["kind"] for row in s.trace])

        s.execution_detail({"id": "tool-a", "title": "list .", "status": "running",
                            "output": "", "error": "", "elapsed_ms": 0})
        s.execution_detail({"id": "tool-a", "title": "list .", "status": "completed",
                            "output": ".", "error": "", "elapsed_ms": 12})
        tools = [row for row in s.trace if row["kind"] == "tool"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["status"], "completed")
        self.assertEqual(tools[0]["output"], ".")

        with usage_log.attempt("openai", "local", {}, s.cancel):
            usage_log.tokens(120, 12, 100, 20)
        with usage_log.attempt("openai", "reviewer", {"purpose": "subagent"}, s.cancel):
            usage_log.tokens(50, 5, 40, 10)
        with usage_log.attempt("codex", "other", {"purpose": "subagent"}, s.cancel):
            usage_log.tokens(80, 4)
        requests = [row for row in s.trace if row["kind"] == "request"]
        self.assertEqual(len(requests), 3)
        self.assertEqual((requests[0]["hit"], requests[0]["miss"]), (100, 20))
        self.assertEqual((requests[1]["hit"], requests[1]["miss"]), (40, 10))
        self.assertEqual(requests[1]["model"], "reviewer")
        self.assertEqual(requests[1]["purpose"], "subagent")
        self.assertIsNone(requests[2]["hit"])
        self.assertEqual(requests[2]["input"], 80)
        self.assertNotIn("private-key-value", json.dumps(s.trace))
        info = desktop_info.query(s, "trajectory")
        self.assertEqual(info["records"], s.trajectory_records())
        self.assertEqual(info["usage"], {"hit": 140, "miss": 30, "requests": 3, "measured": 2})
        self.assertEqual(json.loads(json.dumps(info))["session"], s.session_id)

        key = s.session_id
        checkpoint.autosave(s)
        restored = Session(self.root, lambda *a: None, mode="api")
        checkpoint.switch(restored, self.root, key)
        self.assertEqual(restored.trajectory_records(), s.trajectory_records())
        self.assertEqual(restored.request_usage(), info["usage"])
        self.assertEqual(restored.trace_turn, s.trace_turn)
        self.assertEqual(tools[0]["id"], s.trace[[r["id"] for r in s.trace].index("tool-a")]["id"])

    def test_compaction_emits_local_marker_and_trace(self):
        s = self.session
        s.say("question", "user")
        s.history[-1]["content"] = "question " * 400
        s.say("answer", "agent")
        s.history[-1]["content"] = "answer " * 400
        record = {"start": 0, "through": len(s.history), "before": 9000, "after": 100,
                  "automatic": True, "method": "local"}
        with patch.object(s.model_context, "compactable", return_value=True), \
                patch.object(s.model_context, "compact", return_value=record):
            s.compact_context(automatic=True)
        events = [payload for kind, payload in self.events if kind == "context_compacted"]
        self.assertEqual(events[-1]["method"], "local")
        trace_row = [row for row in s.trace if row["kind"] == "compaction"][-1]
        self.assertEqual(trace_row["method"], "local")
        self.assertTrue(trace_row["automatic"])
        self.assertFalse(trace_row["summary"])

    def test_legacy_checkpoint_gets_a_dialogue_view(self):
        s = self.session
        s.say("question", "user")
        s.say("answer", "agent")
        checkpoint.autosave(s)
        path = checkpoint._path(self.root, s.session_id)
        data = json.loads(path.read_text(encoding="utf-8"))
        data.pop("trajectory", None)
        path.write_text(json.dumps(data), encoding="utf-8")
        restored = Session(self.root, lambda *a: None, mode="api")
        checkpoint.switch(restored, self.root, s.session_id)
        self.assertEqual([row["kind"] for row in restored.trace], ["user", "assistant"])
        self.assertEqual(restored.trace[0]["text"], "question")
        self.assertEqual(restored.trace_turn, 1)

    def test_model_switch_does_not_reuse_the_old_compaction_window(self):
        s = self.session
        s.say("first question", "user")
        s.say("first answer", "agent")
        s.model_context.identity = ("api", "openai", "http://localhost/v1", "local")
        s.model_context.turns = [(1, [{"role": "user", "content": "stale"}])]
        s.model_context.visible_start = 15
        s.model = "other"
        with patch.object(provider, "completion", return_value="next answer"):
            s.turn("switch model")
        self.assertEqual(s.model_context.visible_start, 0)
        self.assertNotEqual(s.model_context.visible_start, 15)


class CompactionEdgeTests(unittest.TestCase):
    def history(self, count=20):
        return [{"role": "user" if i % 2 == 0 else "assistant",
                 "content": f"part {i} " + "v" * 3000} for i in range(count)]

    def test_trimming_never_drops_the_model_summary(self):
        ctx = ModelContext()
        history = self.history(8)
        ctx.trim_at = 60000
        record = ctx.compact(history, summarize=lambda *a: "SUMMARY TO KEEP")
        self.assertTrue(record and record.get("summary"))
        ctx.trim_at = 100
        ctx.begin(("api", "openai", "", "m"), {"role": "system", "content": "system"},
                  history, {"role": "user", "content": json.dumps({"request": "next"})})
        self.assertIn("SUMMARY TO KEEP", json.dumps(ctx.turns))
        self.assertTrue(ctx.compaction["summary"])
        self.assertIn("SUMMARY TO KEEP", json.dumps(ctx.turns[0]))

    def test_restore_keeps_all_dialogue_after_the_compaction_boundary(self):
        ctx = ModelContext()
        history = self.history(20)
        ctx.trim_at = 60000
        ctx.compact(history, summarize=lambda *a: "SUMMARY")
        record = copy.deepcopy(ctx.compaction)
        for i in range(16):
            history.append({"role": "user" if i % 2 == 0 else "assistant",
                            "content": f"after {i} " + "w" * 50})
        restored = ModelContext()
        restored.restore_compaction(history, record)
        self.assertEqual(len(restored.pending), 16)
        self.assertIn("after 0", restored.pending[0]["content"])
        self.assertIn("after 15", restored.pending[-1]["content"])

    def test_model_switch_preserves_summary_and_discards_provider_replay(self):
        ctx=ModelContext()
        history=self.history(20)
        ctx.identity=("api", "openai", "https://one", "one")
        ctx.compact(history, summarize=lambda *_: "Keep confirmed family and assumptions")
        ctx.turns.append((50, [{"role": "assistant", "content": "old", "_replay": "private raw provider data"}]))
        ctx.switch_identity(("api", "openai", "https://two", "two"), history)
        messages,_=ctx.begin(ctx.identity, {"role":"system","content":"system"}, history[-12:],
                             {"role":"user","content":json.dumps({"request":"continue"})})
        self.assertIn("Keep confirmed family", json.dumps(messages))
        self.assertNotIn("private raw provider data", json.dumps(messages))

    def test_small_window_compacts_the_restored_prefix_instead_of_the_last_twelve_messages(self):
        ctx = ModelContext()
        earlier = self.history(8)
        record = ctx.compact(earlier, summarize=lambda *_: "Keep this summary")
        tail = [{"role": "user" if i % 2 == 0 else "assistant",
                 "content": f"after-{i:02d} " + "z" * 1400} for i in range(16)]
        ctx.restore_compaction(earlier + tail, record)
        ctx.pending.append({"role": "user", "content": "Continue"})
        ctx.window_tokens = 8192
        messages, _ = ctx.begin("test", {"role": "system", "content": "system"}, tail[-12:],
                                {"role": "user", "content": '{"request":"Continue"}'})
        self.assertTrue(ctx.request_fits(messages))
        self.assertIn("Keep this summary", str(messages))
        self.assertIn("after-00", str(messages))
        self.assertIn("after-15", str(messages))
        self.assertEqual(json.loads(messages[-1]["content"])["request"], "Continue")

    def test_local_goal_survives_budgeted_resume_with_a_long_pending_dialogue(self):
        ctx = ModelContext()
        earlier = [{"role":"user","content":"Preserve the original sampling units"},
                   {"role":"assistant","content":"Observations " * 1000}]
        record = ctx.compact(earlier)
        tail = [{"role":"user" if i % 2 == 0 else "assistant",
                 "content":f"new-{i:02d} " + "x" * 1400} for i in range(16)]
        ctx.restore_compaction(earlier + tail, record)
        ctx.pending.append({"role":"user","content":"Continue"})
        ctx.window_tokens = 8192
        messages, _ = ctx.begin("test", {"role":"system","content":"system"}, tail[-12:],
                                {"role":"user","content":'{"request":"Continue"}'})
        self.assertTrue(ctx.request_fits(messages))
        self.assertIn("Preserve the original sampling units", str(messages))
        self.assertIn("new-00", str(messages))
        self.assertIn("new-15", str(messages))
        self.assertEqual(str(messages).count("Continue"), 1)

    def test_known_small_window_trims_history_but_never_changes_current_request(self):
        ctx=ModelContext()
        ctx.window_tokens=8192
        ctx.trim_at=19000
        identity=("api","openai","","small")
        ctx.identity=identity
        ctx.schema_bytes=2000
        ctx.turns=[(60000,[{"role":"assistant","content":"old"*20000}])]
        history=self.history(20)
        user={"role":"user","content":json.dumps({"request":"current input is intact"})}
        messages,_=ctx.begin(identity,{"role":"system","content":"system"},history,user)
        self.assertTrue(ctx.request_fits(messages,ctx.schema_bytes))
        self.assertEqual(json.loads(messages[-1]["content"])["request"],"current input is intact")
        with self.assertRaisesRegex(ValueError,"context budget"):
            ctx.check_request([{"role":"user","content":"x"*30000}], 2000)


class CacheAccountingTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": temp.name,
                                      "XDG_CONFIG_HOME": temp.name, "HOME": temp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def test_one_sided_chat_cache_counters_are_derived_from_the_total(self):
        self.assertEqual(provider._chat_cache({"prompt_tokens": 100,
                                               "prompt_cache_hit_tokens": 60}), (60, 40))
        self.assertEqual(provider._chat_cache({"prompt_tokens": 100,
                                               "prompt_cache_miss_tokens": 25}), (75, 25))
        self.assertEqual(provider._chat_cache({"prompt_tokens": 100,
                                               "prompt_tokens_details": {"cached_tokens": 30}}), (30, 70))
        self.assertEqual(provider._chat_cache({"prompt_tokens": 100}), (None, None))
        self.assertEqual(provider._chat_cache({"prompt_tokens":100,"prompt_cache_hit_tokens":90,"prompt_cache_miss_tokens":90}), (None,None))

    def test_last_input_ignores_title_and_compaction_requests(self):
        cancel = threading.Event()
        cancel.oggi_session_id = "session"
        with usage_log.attempt("openai", "m", {"session_id": "session"}, None):
            usage_log.tokens(100, 5)
        with usage_log.attempt("openai", "m", {"session_id": "session", "purpose": "compaction"}, None):
            usage_log.tokens(50, 3)
        with usage_log.attempt("openai", "m", {"session_id": "session", "purpose": "title"}, None):
            usage_log.tokens(40, 2)
        self.assertEqual(usage_log.last_input("session", "m", "openai"), 100)
        with usage_log.attempt("openai", "m", {"session_id": "session"}, None):
            usage_log.tokens(120, 5)
        self.assertEqual(usage_log.last_input("session", "m", "openai"), 120)
        # A background subagent or title must not replace the main chat input.
        with usage_log.attempt("openai", "m", {"session_id": "session", "purpose": "subagent"}, None):
            usage_log.tokens(1000, 1)
        with usage_log.attempt("openai", "m", {"session_id": "session", "purpose": "title"}, None):
            usage_log.tokens(30, 1)
        self.assertEqual(usage_log.last_input("session", "m", "openai"), 120)

    def test_pre_migration_database_is_readable_and_updated(self):
        dbpath=usage_log._file()
        dbpath.parent.mkdir(parents=True)
        with sqlite3.connect(dbpath) as db:
            db.execute("CREATE TABLE requests (time TEXT, session TEXT, provider TEXT, model TEXT, success INTEGER, input INTEGER, output INTEGER, cached INTEGER, uncached INTEGER, latency_ms INTEGER)")
            db.execute("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?)", ("2026-01-01 00:00:00",usage_log._session("legacy"),"openai","m",1,123,4,20,103,20))
        self.assertEqual(usage_log.last_input("legacy","m","openai"),123)
        self.assertEqual(usage_log.session_activity("legacy")[0]["requests"],1)
        with usage_log.attempt("openai","m",{"session_id":"legacy","purpose":"title"},None):
            usage_log.tokens(20,3)
        self.assertEqual(usage_log.last_input("legacy","m","openai"),123)
        self.assertEqual(usage_log.session_activity("legacy")[0]["requests"],2)


class SubagentIsolationTests(unittest.TestCase):
    def test_one_broken_report_keeps_the_other_reports(self):
        def ask(task, observe):
            if task == "bad":
                raise KeyError("missing field")
            return "the good report"

        reports = collect_reports(["bad", "good"], ask, lambda *a: None,
                                  threading.Event(), None)
        self.assertEqual([row["status"] for row in reports], ["failed", "reported"])
        self.assertIn("error", reports[0])
        self.assertEqual(reports[1]["report"], "the good report")


if __name__ == "__main__":
    unittest.main()

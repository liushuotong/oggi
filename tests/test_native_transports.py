"""Offline protocol and in-flight context invariants for named tools."""
import json
import unittest
from unittest.mock import patch

from oggi.agents.llm import provider
from oggi.agents.llm.context import ModelContext, ToolReply
from oggi.agents.llm.deltas import AnswerStream
from oggi.agents.llm.http_worker import read_chat_stream


NAMES = ["grep", "read_text"]
TOOLS = [{"type": "function", "function": {"name": name, "description": name,
          "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}} for name in NAMES]
CALLS = [provider._call(str(i), name, {"path": name}) for i, name in enumerate(NAMES)]


class NativeTransports(unittest.TestCase):
    def setUp(self):
        self.messages = [{"role": "system", "content": "instructions"}, {"role": "user", "content": "inspect"}]
        self.api = {"base_url": "https://example.invalid", "api_key": "", "tools": TOOLS}
        usage = patch.object(provider.usage_log, "attempt")
        usage.start()
        self.addCleanup(usage.stop)

    def round_trip(self, protocol, first, last):
        api = {**self.api, "provider": protocol}
        with patch.object(provider, "_post_json", side_effect=[json.dumps(first), json.dumps(last)]) as post:
            answer = provider.complete(api, "model", self.messages)
            self.assertEqual(answer.calls, CALLS)
            answer.record_results(self.messages, ["a", "b"])
            self.assertEqual(provider.complete(api, "model", self.messages), "done")
        return post.call_args.args[1]

    def test_chat_replay_and_explicit_no_tools(self):
        first = {"choices": [{"message": {"tool_calls": CALLS, "reasoning_content": "reason"}}]}
        last = {"choices": [{"message": {"content": "done"}}]}
        payload = self.round_trip(provider.DEEPSEEK, first, last)
        self.assertEqual(payload["tools"], TOOLS)
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["messages"][-3]["reasoning_content"], "reason")
        self.assertEqual([m["tool_call_id"] for m in payload["messages"][-2:]], ["0", "1"])
        with patch.object(provider, "_post_json", return_value=json.dumps(last)) as post:
            provider.complete({**self.api, "tools": [], "actions": ["reply"]}, "model", self.messages)
            payload = post.call_args.args[1]
        self.assertNotIn("tools", payload)
        self.assertNotIn("tool_choice", payload)
        self.assertIn("grep", payload["messages"][-3]["content"])

    def test_responses_stateless_replay(self):
        calls = [{"type": "function_call", "call_id": call["id"], **call["function"]} for call in CALLS]
        last = {"output": [{"type": "message", "content": [{"type": "output_text", "text": "done"}]}]}
        payload = self.round_trip("responses", {"output": calls}, last)
        self.assertEqual([f["name"] for f in payload["tools"]], NAMES)
        self.assertEqual(payload["input"][-4:-2], calls)
        self.assertEqual(payload["input"][-2:], [{"type": "function_call_output", "call_id": "0", "output": "a"},
                                                {"type": "function_call_output", "call_id": "1", "output": "b"}])

    def test_anthropic_parallel_results_preserve_signed_blocks(self):
        blocks = [{"type": "thinking", "thinking": "reason", "signature": "signed"}]
        blocks.extend({"type": "tool_use", "name": name, "id": str(i), "input": {"path": name}}
                      for i, name in enumerate(NAMES))
        payload = self.round_trip("anthropic", {"content": blocks}, {"content": [{"type": "text", "text": "done"}]})
        self.assertEqual([f["name"] for f in payload["tools"]], NAMES)
        self.assertEqual(payload["messages"][-2]["content"], blocks)
        self.assertEqual([b["tool_use_id"] for b in payload["messages"][-1]["content"]], ["0", "1"])

    def test_pi_replays_named_calls(self):
        assistant = {"role": "assistant", "content": [
            {"type": "toolCall", "id": str(i), "name": name, "arguments": {"path": name}}
            for i, name in enumerate(NAMES)]}
        with patch("oggi.agents.llm.pi.request", return_value={"assistant": assistant}) as request:
            reply = provider.complete({**self.api, "provider": "pi:google"}, "model", self.messages)
        self.assertEqual(reply.calls, CALLS)
        self.assertEqual(reply.replay, assistant)
        self.assertEqual(request.call_args.args[0]["tools"], [f["function"] for f in TOOLS])

    def test_stream_prose_but_hide_structured_operations(self):
        out = []
        stream = AnswerStream(out.append, [], allow_prose=True)
        stream.feed("Found ")
        stream.feed("annotations")
        AnswerStream(out.append, [], allow_prose=True).feed('{"action":"run_command","command":"private"}')
        self.assertEqual("".join(out), "Found annotations")

    def test_stream_only_named_reply_text_and_reject_truncated_tool_batch(self):
        def chunks(name, finish):
            for delta in ({"name": name, "arguments": '{"text":"first'},
                          {"arguments": ' second"}'}):
                choice = {"delta": {"tool_calls": [{"index": 0, "function": delta}]}}
                yield b"data: " + json.dumps({"choices": [choice]}).encode()
            yield b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": finish}]}).encode()
        out = []
        for name in ("reply", "write_file"):
            stream = AnswerStream(out.append, ["reply", "write_file"], allow_prose=True)
            result = read_chat_stream(chunks(name, "tool_calls"), lambda _: None, stream.feed)
            fn = result["choices"][0]["message"]["tool_calls"][0]["function"]
            self.assertEqual(json.loads(fn["arguments"]), {"text": "first second"})
        self.assertEqual(out, ["first", " second"])
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            read_chat_stream(chunks("run_command", "length"), lambda _: None)


class NativeContext(unittest.TestCase):
    def test_cached_wire_size_matches_replay_bytes_and_reuses_unchanged_rows(self):
        ctx = ModelContext()
        rows = [{"role": "user", "content": "中文"}, {"role": "assistant", "content": None,
                                                     "_replay": [{"text": "provider metadata"}]}]
        expected = len(json.dumps([rows[0], rows[1]["_replay"]], ensure_ascii=False).encode())
        self.assertEqual(ctx._request_size(rows), expected)
        with patch.object(json, "dumps", wraps=json.dumps) as dumps:
            ctx.window_tokens = 4096
            self.assertTrue(ctx.request_fits(rows))
            dumps.assert_not_called()
            rows[0]["content"] += "!"
            self.assertEqual(ctx._request_size(rows), expected + 1)
            self.assertEqual(dumps.call_count, 1)

    def test_inflight_compaction_restores_omitted_state_and_preserves_call_pairs(self):
        ctx = ModelContext()
        ctx.window_tokens = 1024
        user = {"role": "user", "content": '{"request":"continue","workspace":"project","current_steps":[]}'}
        system = {"role": "system", "content": "instructions"}
        messages, start = ctx.begin("test", system, [], user)
        ctx.remember(messages, start)
        messages, start = ctx.begin("test", system, [], user)
        self.assertNotIn("workspace", messages[-1]["content"])
        ToolReply([provider._call("old", "list", {})]).record(messages, "old" * 2000)
        ToolReply(CALLS).record_results(messages, ["one", "two"])
        fitted, start = ctx.fit_turn(messages, start, 100)
        self.assertTrue(ctx.request_fits(fitted, 100))
        self.assertEqual(json.loads(fitted[start]["content"])["workspace"], "project")
        self.assertEqual(json.loads(fitted[start]["content"])["request"], "continue")
        self.assertEqual(fitted[-3]["tool_calls"], CALLS)
        self.assertEqual([r["tool_call_id"] for r in fitted[-2:]], ["0", "1"])
        self.assertNotIn("old", str(fitted))
        ctx.remember(fitted, start)
        groups = ctx.details([])["estimated"]
        self.assertGreater(groups["tools"], 0)
        self.assertEqual(groups["messages"], (ctx._wire_size(fitted[start]) + 2) // 3)

    def test_forced_recovery_preserves_request_after_visible_history(self):
        ctx = ModelContext()
        user = {"role": "user", "content": '{"request":"latest"}'}
        messages, start = ctx.begin("test", {"role": "system", "content": "instructions"},
                                    [{"role": "user", "content": "obsolete"}], user)
        ToolReply(CALLS).record_results(messages, ["x" * 8000, "y" * 8000])
        fitted, start = ctx.fit_turn(messages, start, force=True)
        self.assertEqual(json.loads(fitted[start]["content"])["request"], "latest")
        self.assertEqual(fitted[-3]["tool_calls"], CALLS)
        self.assertLess(len(str(fitted)), len(str(messages)))

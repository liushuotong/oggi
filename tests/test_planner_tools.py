import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.file_search import find_files, list_directory
from oggi.agents.agents.planner import converse
from oggi.agents.llm.context import ModelContext
from oggi.agents.llm.settings import DEEPSEEK


class PlannerToolTests(unittest.TestCase):
    def test_last_read_can_inform_a_plan_at_the_inspection_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "observed.nwk").write_text("(A,B);")
            read = json.dumps({"action": "list", "path": "."})
            draft = {"tool": "figure", "args": ["gene-tree", "--input", "observed.nwk", "-o", "tree.pdf"]}
            def answer(api, model, messages):
                if "list" in api["actions"]:
                    return read
                self.assertNotIn("approve", api["actions"])
                self.assertIn("observed.nwk", messages[-2]["content"])
                return json.dumps({"action": "plan", "text": "Plot the tree.", "steps": [draft]})
            with patch("oggi.agents.llm.provider.complete", side_effect=answer) as complete:
                text, plan = converse("Plot the tree", [], [], root, "test", None, threading.Event(),
                                      {"base_url": "http://localhost", "api_key": ""})
            self.assertEqual((text, plan[0]["tool"], complete.call_count), ("Plot the tree.", "figure", 13))
            self.assertFalse((root / "tree.pdf").exists())

    def test_mcp_inspection_uses_workspace_and_preserves_execution_review(self):
        from oggi.plugins import mcp_tools
        api = {"base_url": "http://localhost", "api_key": ""}
        args = ["read", "botany", "demo://markers"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            cancel = threading.Event()
            with patch.object(mcp_tools, "invoke", return_value={"contents": [{"text": "three markers"}]}) as invoke, \
                    patch("oggi.agents.llm.provider.complete", side_effect=[
                        json.dumps({"action":"mcp", "args":args}),
                        json.dumps({"action":"mcp", "args":["call","botany","write"]}),
                        json.dumps({"action":"reply","text":"Three markers."})]) as complete:
                answer, draft = converse("Read the marker catalog", [], [], root, "test", None, cancel, api)
            self.assertEqual((answer, draft), ("Three markers.", None))
            invoke.assert_called_once_with("botany", "demo://markers", operation="read", cancel=cancel, workspace=root)
            self.assertIn("three markers", str(complete.call_args.args[-1]))
            self.assertIn("inspection failed", str(complete.call_args.args[-1]))
    def test_search_nested_files_with_bounds_and_compression(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            data = root / "species"
            data.mkdir()
            (data / "genes.gff3.bgz").touch()
            (data / ".private.gff3").touch()
            (data / "parent").symlink_to(root.parent, target_is_directory=True)
            cancel = threading.Event()
            self.assertEqual(find_files(root, ".", ["*.gff3"], cancel)["files"], [str(Path("species", "genes.gff3.bgz"))])
            outside = root / "other"
            outside.mkdir()
            (outside / "outside.fa").touch()
            self.assertEqual(find_files(data, "..", ["*.fa"], cancel)["files"], [str(outside / "outside.fa")])

    def test_native_calls_preserve_prefix_ids_and_usage_across_turns(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "rice.fna.gz").touch()
            replies = [{"action": "find", "patterns": ["*.fna"]}, {"action": "reply", "text": "rice.fna.gz"},
                       {"action": "ask", "text": "Which family?"}]
            requests = []
            def endpoint(url, payload, **kwargs):
                requests.append(json.loads(json.dumps(payload)))
                call = {"id": f"call{len(requests)}", "type": "function", "function": {
                    "name": "next_action", "arguments": json.dumps(replies.pop(0))}}
                return json.dumps({"choices": [{"message": {"tool_calls": [call], "reasoning_content": "trace", "content": "checking"}}],
                                   "usage": {"prompt_cache_hit_tokens": 16, "prompt_cache_miss_tokens": 8}})
            ctx = ModelContext()
            api = {"provider": DEEPSEEK, "base_url": "https://api.deepseek.com", "api_key": "test", "effort": "high"}
            with patch("oggi.agents.llm.provider._post_json", side_effect=endpoint):
                for prompt in ["Find genomes", "What do you need?"]:
                    converse(prompt, [], [], root, "test", None, threading.Event(), api, context=ctx)
            for before, after in zip(requests, requests[1:]):
                self.assertEqual(before["messages"], after["messages"][:len(before["messages"])])
                self.assertEqual(before["tools"], after["tools"])
            self.assertEqual(requests[1]["messages"][-2]["reasoning_content"], "trace")
            self.assertEqual(requests[1]["messages"][-2]["content"], "checking")
            self.assertEqual(requests[0]["thinking"], {"type": "enabled"})
            self.assertEqual(requests[0]["reasoning_effort"], "high")
            observation = requests[1]["messages"][-1]
            self.assertEqual((observation["role"], observation["tool_call_id"]), ("tool", "call1"))
            self.assertIn("rice.fna.gz", observation["content"])
            self.assertEqual((ctx.measured, ctx.hit, ctx.miss), (3, 48, 24))

    def test_bad_reply_is_retried_and_never_converted_to_approval(self):
        api = {"base_url": "http://localhost", "api_key": ""}
        with tempfile.TemporaryDirectory() as folder:
            args = ("hello", [], [], Path(folder), "test", None, threading.Event(), api)
            with patch("oggi.agents.llm.provider.complete", side_effect=["{}", '{"action":"reply","text":"Hi"}']):
                self.assertEqual(converse(*args), ("Hi", None))
            with patch("oggi.agents.llm.provider.complete", side_effect=["[]", '{"action":"approve","review_id":"1"}']):
                self.assertIsNone(converse(*args)[1])

    def test_context_sends_state_changes_and_restores_snapshot_after_pruning(self):
        ctx = ModelContext()
        system = {"role": "system", "content": "test"}

        def begin(plan, run):
            state = {"request": "continue", "current_steps": plan, "last_run": run, "review_id": None}
            msgs, start = ctx.begin("model", system, [], {"role": "user", "content": json.dumps(state)})
            return msgs, start, json.loads(msgs[-1]["content"])

        plan = [{"tool": "identify"}]
        run = {"status": "completed"}
        msgs, start, state = begin(plan, run)
        self.assertEqual(state["current_steps"], plan)
        ctx.remember(msgs, start)
        self.assertEqual(begin(plan, run)[2], {"request": "continue", "review_id": None})
        # A failed attempt must not advance the remembered state.
        self.assertIsNone(begin([], None)[2]["last_run"])
        msgs, start, state = begin([], None)
        self.assertEqual(state["current_steps"], [])
        ctx.remember(msgs, start)
        ctx.turns.insert(0, (160_001, []))
        self.assertIn("last_run", begin([], None)[2])
        self.assertIn("last_run", begin([], None)[2])

    def test_session_omits_only_echoes_of_delivered_model_text(self):
        from oggi.agents.agents.conversation import Session
        with tempfile.TemporaryDirectory() as folder:
            session = Session(Path(folder), lambda *_: None)
            session.api = {"provider": DEEPSEEK, "base_url": "https://api.deepseek.com", "api_key": "test"}
            session.model = "test"
            requests = []

            def endpoint(url, payload, **kwargs):
                requests.append(payload)
                fn = {"name": "next_action", "arguments": json.dumps({"action":"reply","text":"Model answer."})}
                return json.dumps({"choices":[{"message":{"tool_calls":[{"id":"id","function":fn}]}}]})

            with patch("oggi.agents.llm.provider._post_json", side_effect=endpoint):
                session.turn("first")
                session.say("A local observation.")
                session.turn("second")
            tail = json.loads(requests[1]["messages"][-1]["content"])
            self.assertEqual(tail["recent_terminal_messages"], [{"role":"assistant","content":"A local observation."}])
            self.assertIn("Model answer.", str(requests[1]["messages"][:-1]))

    def test_grouped_observations_replay_each_result_and_never_execute_batched_consent(self):
        calls = [{"id": name, "function": {"name": "next_action",
                  "arguments": json.dumps({"action": "help", "tool": name})}} for name in ("reduce", "identify")]
        mixed = [calls[0], {"id": "approval", "function": {"name": "next_action",
                  "arguments": json.dumps({"action": "approve", "review_id":"1"})}}]
        final = [{"id":"answer", "function":{"name":"next_action",
                  "arguments":json.dumps({"action":"reply","text":"Done."})}}]
        script = iter([mixed, calls, final])
        payloads = []

        def endpoint(url, payload, **kwargs):
            payloads.append(payload)
            return json.dumps({"choices":[{"message":{"tool_calls":next(script),"reasoning_content":"retained"}}]})

        api = {"provider": DEEPSEEK, "base_url": "https://api.deepseek.com", "api_key":"test"}
        with tempfile.TemporaryDirectory() as folder, patch("oggi.agents.llm.provider._post_json", side_effect=endpoint):
            answer = converse("Read both manuals", [], [], Path(folder), "test", None, threading.Event(),
                              api, review_id="1", context=ModelContext())
        self.assertEqual(answer, ("Done.", None))
        self.assertFalse(any(msg["role"]=="tool" for msg in payloads[1]["messages"]))
        assistant, first, second = payloads[-1]["messages"][-3:]
        self.assertEqual(assistant["tool_calls"], calls)
        self.assertEqual(assistant["reasoning_content"], "retained")
        self.assertEqual([first["tool_call_id"], second["tool_call_id"]], ["reduce", "identify"])
        self.assertIn("oggi reduce", first["content"])
        self.assertIn("oggi identify", second["content"])

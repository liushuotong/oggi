import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.file_search import find_files
from oggi.agents.agents.planner import converse
from oggi.agents.llm.context import ModelContext
from oggi.agents.llm.settings import DEEPSEEK


class PlannerToolTests(unittest.TestCase):
    def test_search_nested_files_with_bounds_and_compression(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            data = root / "species"
            data.mkdir()
            (data / "genes.gff3.bgz").touch()
            (data / ".private.gff3").touch()
            (data / "parent").symlink_to(root.parent, target_is_directory=True)
            cancel = threading.Event()
            self.assertEqual(find_files(root, ".", ["*.gff3"], cancel)["files"], ["species/genes.gff3.bgz"])
            with self.assertRaises(ValueError):
                find_files(root, "..", ["*"], cancel)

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
                return json.dumps({"choices": [{"message": {"tool_calls": [call], "reasoning_content": "trace"}}],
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

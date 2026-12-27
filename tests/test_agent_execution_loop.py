"""Real files and child processes behind scripted model turns."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.llm.context import ToolReply


def batch(*items):
    return ToolReply([{"id": str(i), "type": "function", "function": {
        "name": name, "arguments": json.dumps(args)}} for i, (name, args) in enumerate(items)])


def draft(*steps):
    return batch(("plan", {"steps": list(steps)}))


def join(source, key, dest):
    return {"tool": "table-join", "args": ["--input", source, "--right", "right.tsv", "--key", key, "-o", dest]}


class ExecutionLoop(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"HOME": temp.name, "XDG_STATE_HOME": temp.name, "XDG_CONFIG_HOME": temp.name})
        env.start()
        self.addCleanup(env.stop)
        self.events = []
        self.s = Session(self.root, lambda event, data: self.events.append((event, data)), mode="api")
        self.s.api = {"base_url": "http://localhost", "api_key": ""}
        self.s.model = "test"
        (self.root / "left.tsv").write_text("ID\tleft\n1\t5\n")
        (self.root / "right.tsv").write_text("ID\tright\n1\t7\n")

    def turn(self, *script, prompt="Run the analysis", **kwargs):
        calls = iter(script)
        def complete(mode, messages, model, cancel, *, api):
            block = next(calls)
            return block(api, messages) if callable(block) else block
        with patch("oggi.agents.llm.provider.completion", side_effect=complete):
            self.s.turn(prompt, **kwargs)
        self.assertEqual(list(calls), [])

    def test_auto_plan_repair_keeps_verified_steps_and_log(self):
        first = join("left.tsv", "ID", "joined.tsv")
        bad = join("joined.tsv", "invalid", "failed.tsv")
        good = join("joined.tsv", "ID", "final.tsv")
        (self.root / "extra.tsv").write_text("ID\textra\n1\t9\n")
        bad["args"][3] = good["args"][3] = "extra.tsv"
        def repair(api, messages):
            state = json.loads(messages[-1]["content"])
            self.assertEqual(state["status"], "failed")
            self.assertNotEqual(state["returncode"], 0)
            self.assertIn("invalid", state["failure"]["output"])
            self.assertTrue(Path(state["failure"]["log"]).exists())
            self.assertEqual(state["available_outputs"], ["joined.tsv"])
            self.mtime = (self.root / "joined.tsv").stat().st_mtime_ns
            return draft(first, good)
        self.turn(draft(first, bad), repair, "Done")
        self.assertEqual(self.mtime, (self.root / "joined.tsv").stat().st_mtime_ns)
        self.assertIn("1\t5\t7\t9", (self.root / "final.tsv").read_text())
        self.assertEqual([row["status"] for row in self.s.result["steps"]], ["completed"]*2)
        self.assertFalse(self.s.steps)
        self.assertNotIn("Proceed with", str(self.events))

    def test_preflight_repair_and_real_execution(self):
        def repair(api, messages):
            state = json.loads(messages[-1]["content"])
            self.assertIn("Missing input", state["issues"][0]["message"])
            self.assertFalse((self.root / ".oggi/agent-runs").exists())
            return draft(join("left.tsv", "ID", "result.tsv"))
        self.turn(draft(join("missing", "ID", "result.tsv")), repair, "Done")
        self.assertTrue((self.root / "result.tsv").is_file())

    def test_native_batches_errors_order_and_command_retry(self):
        write = ("write_file", {"path": "clean.py", "content": "raise ValueError('bad value')"})
        run = ("run_command", {"argv": [sys.executable, "clean.py"]})
        edit = ("edit_file", {"path": "clean.py", "old_string": "raise ValueError('bad value')",
                              "new_string": "print(117)"})
        def initial(api, messages):
            names = {f["function"]["name"]: f["function"]["parameters"] for f in api["tools"]}
            self.assertIn("run_command", names)
            self.assertNotIn("argv", names["grep"]["properties"])
            self.assertNotIn("action", names["read_text"]["properties"])
            return batch(("list", {}), ("read_text", {"path": "left.tsv"}), write, run)
        def repair(api, messages):
            self.assertEqual([m["tool_call_id"] for m in messages[-4:]], ["0", "1", "2", "3"])
            self.assertIn("bad value", json.loads(messages[-1]["content"])["output"])
            return batch(("unknown", {}), edit, run)
        def done(api, messages):
            self.assertIn("Tool error", messages[-3]["content"])
            self.assertIn("117", messages[-1]["content"])
            return "finished"
        self.turn(initial, repair, done)
        self.assertIn("finished", str(self.s.history))
        self.assertTrue(any(t == "execution_detail" and d["status"] == "failed" for t,d in self.events))

    def test_no_writes_in_plan_mode_or_non_executing_turn(self):
        def attempt(api, msgs):
            self.assertFalse({"run_command", "write_file", "edit_file"} & set(api["actions"]))
            return batch(("write_file", {"path": "forbidden", "content": "no"}))
        self.turn(attempt, "design", prompt="先只设计方案，不要计算")
        self.turn(attempt, "held", allow_run=False)
        self.s.permission_policy.set_options({"auto_execute": False})
        self.turn(attempt, "held")
        self.s.permission_policy.set_options({"auto_execute": True})
        self.turn(attempt, draft(join("left.tsv", "ID", "result.tsv")), prompt="/plan prepare")
        self.assertTrue(self.s.review_id)
        self.assertFalse((self.root / "forbidden").exists())
        self.assertFalse((self.root / "result.tsv").exists())

    def test_strict_delegate_is_an_observation(self):
        self.s.permission_policy.set_mode("strict")
        def check(api, messages):
            self.assertIn("delegate", messages[-1]["content"])
            self.assertIn("权限", messages[-1]["content"])
            return "I could not delegate"
        self.turn(batch(("delegate", {"tasks": ["inspect"]})), check)

    def test_tool_budget_applies_to_each_call_and_stops_writes(self):
        self.s.permission_policy.set_options({"max_tool_steps": 1})
        def summarize(api, messages):
            self.assertEqual(api["tools"], [])
            self.assertIn("budget exhausted", str(messages))
            return "partial"
        self.turn(batch(("list", {}), ("write_file", {"path": "late", "content": "no"})), summarize)
        self.assertFalse((self.root / "late").exists())

    def test_repair_budget_and_partial_output(self):
        self.s.permission_policy.set_options({"max_auto_fix": 1})
        step = join("left.tsv", "ID", "partial.tsv")
        code = "import sys;open('partial.tsv','w').write('keep');sys.stderr.write('bad data');sys.exit(1)"
        with patch("oggi.agents.tools.registry.command", return_value=[sys.executable, "-c", code]):
            self.turn(draft(step), draft(step))
        self.assertEqual((self.root / "partial.tsv").read_text(), "keep")
        self.assertEqual(len(list((self.root/".oggi/agent-runs").glob("*/run.json"))), 1)
        self.assertIn("次数已用完", self.s.history[-1]["content"])
        self.assertIn("partial.tsv", self.s.history[-1]["content"])

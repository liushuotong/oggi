import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import instructions, planner
from oggi.agents.llm.context import ModelContext


class InstructionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "repo"
        self.cwd = self.root / "one" / "two"
        self.cwd.mkdir(parents=True)
        (self.root / ".git").touch()
        self.config = base / "config" / "oggi"
        self.config.mkdir(parents=True)
        self.codex = base / "codex"
        self.codex.mkdir()
        env = patch.dict(os.environ, XDG_CONFIG_HOME=str(self.config.parent),
                         CODEX_HOME=str(self.codex), OGGI_USE_CODEX_INSTRUCTIONS="0")
        env.start()
        self.addCleanup(env.stop)

    def texts(self):
        return [d["text"] for d in instructions.load(self.cwd)]

    def test_order_and_override(self):
        (self.root.parent / "AGENTS.md").write_text("outside")
        (self.config / "AGENTS.md").write_text("global")
        (self.config / "AGENTS.override.md").write_text("override")
        (self.root / "AGENTS.md").write_text("root")
        (self.cwd.parent / "AGENTS.override.md").write_text("   ")
        (self.cwd.parent / "AGENTS.md").write_text("middle")
        (self.cwd / "AGENTS.override.md").write_text("closest")
        (self.cwd / "AGENTS.md").write_text("unused")
        self.assertEqual(self.texts(), ["override", "root", "middle", "closest"])
        (self.root / ".git").unlink()
        self.assertEqual(self.texts(), ["override", "closest"])

    def test_initialize_and_list_do_not_overwrite_or_print_instructions(self):
        from oggi.agents.agents.instruction_files import initialize, summary, describe
        self.assertIn("Created", initialize(self.cwd))
        path = self.cwd / "AGENTS.md"
        path.write_text("private local preferences")
        self.assertIn("Already exists", initialize(self.cwd))
        self.assertEqual(path.read_text(), "private local preferences")
        self.assertIn(str(path), summary(self.cwd))
        self.assertNotIn("private local preferences", str(describe(self.cwd)))
        self.assertNotIn("private local preferences", summary(self.cwd))
        path.with_name("AGENTS.override.md").write_text("newer")
        self.assertIn("Existing override", initialize(self.cwd))

    def test_codex_opt_in(self):
        (self.codex / "AGENTS.md").write_text("private")
        self.assertEqual(self.texts(), [])
        self.assertEqual(instructions.load(self.codex), [])
        os.environ["OGGI_USE_CODEX_INSTRUCTIONS"] = "1"
        self.assertEqual(self.texts(), ["private"])
        (self.config / "AGENTS.md").write_text("oggi")
        self.assertEqual(self.texts(), ["oggi"])

    def test_budget_respects_utf8(self):
        (self.root / "AGENTS.md").write_text("a" * (instructions.MAX_BYTES - 4))
        (self.cwd / "AGENTS.md").write_text("中文")
        doc = instructions.load(self.cwd)[1]
        self.assertTrue(doc["truncated"])
        self.assertEqual(doc["text"], "中")

    def test_private_content_and_links(self):
        (self.root / "AGENTS.md").write_text("API_KEY=example_placeholder")
        (self.cwd / "AGENTS.md").symlink_to(self.root / "AGENTS.md")
        self.assertEqual(self.texts(), [""])
        self.assertTrue(instructions.load(self.cwd)[0]["blocked"])
        self.assertEqual(instructions.guidance(self.cwd), "")

    @patch.object(planner.provider, "completion", return_value="ok")
    def test_global_memory_is_reloaded_without_entering_chat_history(self, completion):
        path = instructions.memory_path()
        path.parent.mkdir()
        ctx = ModelContext()
        for workspace, note in ((self.cwd, "First reusable note"), (self.root, "Second reusable note")):
            path.write_text(note, encoding="utf-8")
            planner.converse("question", [], [], workspace, "test", None, threading.Event(),
                             api={"base_url": "https://example.invalid"}, context=ctx)
            self.assertIn(note, completion.call_args.args[1][0]["content"])
            self.assertNotIn(note, str(ctx.turns))
        path.write_text("API_KEY=example_placeholder")
        self.assertEqual(instructions.memory_guidance(), "")

    @patch.object(planner.provider, "completion", return_value="ok")
    def test_refresh_each_turn(self, completion):
        ctx = ModelContext()
        for text in ("first preference", "second preference"):
            (self.cwd / "AGENTS.md").write_text(text)
            planner.converse("question", [], [], self.cwd, "test", None, threading.Event(),
                             api={"base_url": "https://example.invalid"}, context=ctx)
            self.assertIn(text, completion.call_args.args[1][0]["content"])
        self.assertNotIn("first preference", str(completion.call_args.args[1]))
        self.assertNotIn("second preference", str(ctx.turns))

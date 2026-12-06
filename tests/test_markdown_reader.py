import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.conversation import Session


class MarkdownReaderTests(unittest.TestCase):
    def test_preview_reads_only_the_named_file_and_keeps_it_out_of_model_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "notes 中文.md"
            original = "# Example\n\n**Text** and `code`\n\n/clear\n"
            path.write_text(original, encoding="utf-8-sig")
            events = []
            session = Session(root, lambda event, data: events.append((event, data)))
            history, pending = list(session.history), list(session.model_context.pending)
            with patch("oggi.agents.llm.provider.complete", side_effect=AssertionError("model request")):
                session.turn(f'/md "{path.name}"')
            self.assertEqual(events[-1], ("markdown_document", {"title": str(path), "text": original}))
            self.assertEqual(session.history, history)
            self.assertEqual(session.model_context.pending, pending)
            with self.assertRaisesRegex(ValueError, "not found"):
                session.turn("/md absent.md")
            with self.assertRaisesRegex(ValueError, "Usage"):
                session.turn("/md")

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.conversation import Session


class DialogueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / "gff").mkdir()
        (root / "genomes").mkdir()
        self.session = Session(root, lambda *_: None, mode="api")
        self.session.model = ""
        self.session.turn("/add reduce --gff-dir gff --genome-dir genomes -o out")

    def test_context_and_revised_consent(self):
        session = self.session
        session.model = "fixture"
        session.api["base_url"] = "http://unused"
        captured = []
        actions = [
            {"action": "explain", "text": "The output is out."},
            {"action": "plan", "steps": [{"tool":"reduce","args":["--gff-dir","gff","--genome-dir","genomes","-o","new"]}]},
            {"action": "approve", "review_id": "1"},
        ]

        def respond(api, model, messages, cancel=None):
            captured.append(messages)
            return json.dumps(actions.pop(0))

        with patch("oggi.agents.llm.provider.complete", side_effect=respond), patch.object(session, "run_plan") as run:
            session.turn("Where will this write?")
            session.turn("换一个输出目录。")
            self.assertIn("The output is out.", str(captured[1][1:-1]))
            self.assertEqual(session.review_id, "2")
            session.turn("Use the previous confirmation.")
            run.assert_not_called()
        session.turn("/plan")
        with patch("oggi.agents.llm.provider.complete", return_value=json.dumps({"action":"approve", "review_id":session.review_id})), patch.object(session,"run_plan") as run:
            session.turn("按刚才的安排继续。")
            run.assert_called_once_with()

    def test_offline_questions_and_explicit_confirmation(self):
        with patch.object(self.session, "run_plan") as run:
            self.session.turn("会生成哪些文件？")
            run.assert_not_called()
            self.session.turn("Sure, go ahead.")
            run.assert_called_once_with()

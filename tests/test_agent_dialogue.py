import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.agents.conversation import Session


class DialogueTests(unittest.TestCase):
    @patch("shutil.which", return_value="/bin/tool")
    def test_plan_continues_in_chat_and_workflow_reuses_existing_recipe(self, _which):
        events = []
        s = Session(self.session.workspace, lambda name, data: events.append((name, data)), mode="chatgpt")
        s.model = "fixture"
        (s.workspace / "family.hmm").touch()
        outline = "检查输入文件及其配对关系。"
        words = ["family", "--gff-dir", "gff", "--genome-dir", "genomes", "--hmm", "family.hmm", "-o", "out"]
        with patch("oggi.agents.llm.chatgpt.completion", side_effect=[
                json.dumps({"action": "reply", "text": outline}),
                json.dumps({"action": "workflow", "args": words, "text": "按已有文件生成流程。"})
        ]) as model, patch.object(s, "run_plan") as run:
            s.turn("/plan")
            self.assertTrue(s.plan_mode)
            model.assert_not_called()
            s.turn("请比较示例目录中 A 组和 B 组的候选序列。")
            self.assertIn("oggi identify", model.call_args.args[0][0]["content"])
            s.turn("/plan")
            self.assertEqual(model.call_count, 1)
            self.assertEqual(events[-2][1]["item"]["text"], outline)
            s.turn("/workflow 按刚才的步骤生成命令，输出到 out")
            state = json.loads(model.call_args.args[0][-1]["content"])
            self.assertEqual(state["previous_reply"], outline)
            self.assertEqual(state["request"], "按刚才的步骤生成命令，输出到 out")
            self.assertEqual([step["tool"] for step in s.steps], ["reduce", "identify", "subcoli", "cluster"])
            self.assertTrue(s.review_id)
            run.assert_not_called()
            s.turn("/plan off")
            self.assertFalse(s.plan_mode)
            self.assertEqual(len(s.steps), 4)
            self.session.turn("/workflow " + " ".join(words))
            self.assertEqual(s.steps, self.session.steps)

    def test_workflow_after_normal_reply_and_checkpoint(self):
        s = self.session
        s.model = "fixture"
        s.api["base_url"] = "http://unused"
        s.turn("/clear")
        with patch("oggi.agents.llm.provider.complete", side_effect=[
                json.dumps({"action": "reply", "text": "First inspect the inputs."}),
                json.dumps({"action": "reply", "text": "Check the manifest before identify."}),
        ]) as model:
            s.turn("Help me design a workflow")
            s.turn("/plan")
            s.turn("/save")
            s.turn("/clear")
            s.turn("/plan off")
            s.turn("/resume saved")
            self.assertTrue(s.plan_mode)
            s.turn("/workflow")
            state = json.loads(model.call_args.args[2][-1]["content"])
            self.assertEqual(state["previous_reply"], "First inspect the inputs.")
            self.assertEqual(s.last_reply, "Check the manifest before identify.")
            self.assertEqual(s.steps, [])
            with patch.object(s, "run_plan") as run:
                s.turn("/run")
                run.assert_not_called()

    def test_plan_task_reaches_selected_chatgpt_model_without_shell_parsing(self):
        session = Session(self.session.workspace, lambda *_: None, mode="chatgpt")
        session.model = "fixture"
        session.model_efforts[session.effort_key()] = "high"
        prompt = "检查 A/B 两组示例数据\n保留 O'Brien 和 \"sample A\""
        with patch("oggi.agents.llm.chatgpt.completion",
                   return_value=json.dumps({"action": "reply", "text": "方案概述"})) as model:
            session.turn("/plan  " + prompt)
            model.assert_called_once()
            messages, selected, _ = model.call_args.args
            self.assertEqual(selected, "fixture")
            self.assertEqual(model.call_args.kwargs["effort"], "high")
            request = json.loads(messages[-1]["content"])
            self.assertEqual(request["request"], prompt)
            self.assertEqual(request["workspace"], str(session.workspace.resolve()))
            self.assertEqual(session.history[-1]["content"], "方案概述")
            self.assertEqual(session.steps, [])

    def test_plan_revises_draft_without_accepting_previous_review(self):
        session = self.session
        session.model = "fixture"
        session.api["base_url"] = "http://unused"
        prior = session.review_id
        self.assertIsNotNone(prior)
        revised = {"action": "plan", "steps": [{"tool": "reduce", "args": [
            "--gff-dir", "gff", "--genome-dir", "genomes", "-o", "revised"]}]}
        with patch("oggi.agents.llm.provider.complete", side_effect=[
                json.dumps({"action": "approve", "review_id": prior}), json.dumps(revised)]) as model, \
                patch.object(session, "run_plan") as run:
            session.turn("/plan revise the output folder")
            run.assert_not_called()
            self.assertNotIn("approve", model.call_args.args[0]["actions"])
            self.assertNotEqual(session.review_id, prior)
            self.assertIn("revised", session.steps[0]["args"])
            self.assertEqual(session.draft_requests[-1], "revise the output folder")
            model.reset_mock()
            session.turn("/plan")
            model.assert_not_called()
            self.assertIn("revised", session.history[-1]["content"])

    def test_plan_without_model_or_draft_is_local_and_never_runs(self):
        events = []
        session = self.session
        session.emit = lambda name, data: events.append(data)
        with patch.object(session, "run_plan") as run:
            session.turn("/plan yes")
            self.assertIn("/login", events[-1]["item"]["text"])
            run.assert_not_called()
            session.turn("/clear")
            session.turn("/plan  ")
            self.assertIn("/plan TASK", events[-1]["item"]["text"])

    def test_agent_prose_and_activity_filter_decorative_symbols(self):
        from oggi.agents.llm.context import ModelContext, plain_prose
        events = []
        text = "\u2705 Found 2 genes \U0001f9ec \U0001f469\u200d\U0001f4bb"
        ModelContext(thinking_changed=events.append).model_activity(text)
        self.assertEqual(events, ["Found 2 genes"])
        self.assertEqual(plain_prose("A → B   3 × 4   \u2640"), "A → B   3 × 4   \u2640")
        session = self.session
        session.model = "fixture"
        session.api["base_url"] = "http://unused"
        reply = json.dumps({"action": "reply", "text": text})
        with patch("oggi.agents.llm.provider.complete", return_value=reply):
            session.turn("check")
        self.assertEqual(session.history[-1]["content"], "Found 2 genes")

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

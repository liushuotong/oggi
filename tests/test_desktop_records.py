from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from oggi.agents.agents import checkpoint, chat_records, desktop_workflow
from oggi.agents.agents.conversation import Session


class DesktopRecords(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"HOME":temp.name, "XDG_STATE_HOME":temp.name,
                        "XDG_CONFIG_HOME":temp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.session = Session(self.root, lambda *_: None, mode="api")
        self.key = self.session.session_id

    def move(self, action, area="active"):
        return chat_records.handle(self.session, {"action":action, "path":str(self.root),
                                                  "source":area, "id":self.key})

    def test_move_and_restore_design(self):
        s = self.session
        value = desktop_workflow.design_turn(s, "家族：XYZ；物种：甲、乙；输入：a.faa；目标：比较成员差异")
        self.assertTrue(value["nodes"])
        self.assertEqual(len(value["discussion"]), 2)
        source = checkpoint._path(self.root, self.key)
        content = source.read_bytes()
        self.move("complete")
        self.assertTrue(chat_records.catalog([self.root])[0]["completed"])
        self.move("reopen")
        self.assertFalse(chat_records.catalog([self.root])[0]["completed"])
        self.move("archive")
        self.assertNotEqual(s.session_id, self.key)
        self.assertFalse(checkpoint.choices(self.root)["chats"])
        self.move("trash", "archive")
        self.move("restore","trash")
        self.assertEqual(source.read_bytes(),content)
        checkpoint.switch(s,self.root,self.key)
        self.assertEqual(s.design,value)
        self.assertIsNone(s.review_id)

    def test_cross_workspace_restore_and_collision(self):
        second=self.root/"second"
        second.mkdir()
        self.session.say("saved")
        checkpoint.autosave(self.session)
        self.move("trash")
        checkpoint.switch(self.session,second,"new")
        source=checkpoint._path(self.root,self.key)
        source.write_text("newer contents")
        with self.assertRaises(ValueError):self.move("restore","trash")
        self.assertEqual(source.read_text(),"newer contents")
        source.unlink()
        self.move("restore","trash")
        self.assertEqual(checkpoint.read(self.root,self.key)["history"][0]["content"],"saved")
        self.assertEqual(self.session.workspace,second)

    def test_preview_and_add_do_not_execute(self):
        (self.root/"example.fa").write_text(">a\nAAA\n")
        data={"tool":"fasta-stats","args":"--input example.fa -o lengths.tsv"}
        preview=desktop_workflow.prepare(self.session,data)
        self.assertEqual(preview["issues"],[])
        self.assertFalse(self.session.steps)
        desktop_workflow.prepare(self.session,data,True)
        self.assertIsNone(self.session.review_id)
        self.assertTrue(self.session.plan_mode)
        self.assertFalse((self.root/"lengths.tsv").exists())

    def test_manual_title_survives_moves_and_subsequent_autosaves(self):
        from oggi.agents.agents import chat_titles
        s = self.session
        s.say("Example")
        checkpoint.autosave(s)
        before=checkpoint._path(self.root,self.key).read_bytes()
        chat_records.handle(s, {"action":"rename", "id":self.key,"path":str(self.root),"title":"新项目"})
        self.assertEqual(checkpoint._path(self.root,self.key).read_bytes(),before)
        s.say("Next")
        checkpoint.autosave(s)
        self.assertEqual(self.move("archive")["archive"][0]["title"],"新项目")
        self.move("restore","archive")
        self.assertEqual(checkpoint.choices(self.root)["chats"][0]["title"],"新项目")
        with self.assertRaises(ValueError):
            chat_titles.rename(self.root,self.key,"  ")

    def test_title_uses_current_model_and_cannot_override_manual_name(self):
        from oggi.agents.agents import chat_titles
        import threading
        s=self.session
        s.say("What is the project?", "user")
        s.say("We are comparing gene families.")
        checkpoint.autosave(s)
        s.model="offline-test"
        complete=threading.Event()
        titles=chat_titles.AutoTitles(lambda *_:complete.set())
        with patch.object(chat_titles.provider,"completion",return_value="Gene family comparison") as call:
            titles.update(s)
            call.assert_not_called()
            titles.enable(True)
            titles.update(s)
            self.assertTrue(complete.wait(3))
            self.assertEqual(checkpoint.choices(self.root)["chats"][0]["title"],"Gene family comparison")
            chat_titles.rename(self.root,self.key,"Manual")
            titles.update(s)
            self.assertEqual(call.call_count,1)
            self.assertEqual(checkpoint.choices(self.root)["chats"][0]["title"],"Manual")
            self.assertFalse(chat_titles._excerpt([{"role":"user","content":"api_key=demo_only"}]))

    def test_independent_tasks_do_not_execute(self):
        from oggi.agents.agents import planner
        s=self.session
        s.model="offline-test"
        with patch.object(planner,"converse",return_value=("ok",None)) as call:
            desktop_workflow.investigations(s,["First question","Second question"])
        self.assertEqual(call.call_count,2)
        self.assertTrue(all(item.kwargs["_subagent"] for item in call.call_args_list))
        self.assertIsNone(s.review_id)
        self.assertEqual(len(s.history),3)

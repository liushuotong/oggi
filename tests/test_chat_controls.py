"""Queue admission, stale controls and exact desktop conversation prefixes."""
from collections import deque
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents import chat_input, checkpoint
from oggi.agents.agents.conversation import Session


class ChatControls(unittest.TestCase):
    def test_steering_precedes_priority_and_ordinary_input(self):
        pending = deque()
        for key, priority, steer in [(1,False,False), (2,True,False), (3,True,True),
                                      (4,False,False), (5,True,False), (6,True,True)]:
            chat_input.enqueue(pending,chat_input.Input(str(key),None,key,priority,[],[],steer))
        self.assertEqual([row.id for row in pending],[3,6,2,5,1,4])
        with self.assertRaises(ValueError):
            chat_input.edit_queue(pending,dict(id=2,action="up"),"current")
        chat_input.edit_queue(pending,dict(id=1,action="up"),"current")
        chat_input.edit_queue(pending,dict(id=1,action="remove"),"current")
        self.assertEqual([row.id for row in pending],[3,6,2,5,4])
        with self.assertRaises(ValueError):
            chat_input.edit_queue(pending,dict(id=1,action="edit",message="late"),"current")

    def test_queue_edit_drops_old_read_grants_and_prior_consent(self):
        ref="/project/reference"
        pending=deque([chat_input.Input("old\n"+json.dumps(ref),"approval",7,False,[ref],[])])
        with self.assertRaises(ValueError):
            chat_input.edit_queue(pending,dict(id=7,action="steer"),"current")
        chat_input.edit_queue(pending,dict(id=7,action="edit",message="new"),"current")
        self.assertEqual(pending[0].references,[])
        self.assertIsNone(pending[0].review)
        chat_input.edit_queue(pending,dict(id=7,action="steer"),"current")
        self.assertTrue(pending[0].steer)

    def test_fork_has_no_future_data_or_parent_authorization(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"HOME":tmp,"XDG_STATE_HOME":tmp,"XDG_CONFIG_HOME":tmp}):
            root=Path(tmp).resolve()
            s=Session(root,lambda *_:None,mode="api")
            s.desktop_activity=True
            for role,text in [("user","repeat"),("agent","first answer"),("user","repeat"),("agent","future")]:
                s.say(text,role)
            s.input_references["2"]={"images":[str(root/"image.png")],"references":[]}
            s.review_id="secret approval"
            s.steps=[{"tool":"future"}]
            before=s.session_id
            result=chat_input.fork(s,{"index":2,"edit":True})
            record=checkpoint.read(root,result["id"])
            self.assertEqual(record["history"],s.history[:2])
            self.assertEqual(record["last_reply"],"first answer")
            self.assertNotIn("future",str(record))
            self.assertNotIn("approval",str(record))
            self.assertFalse(record["input_references"])
            self.assertEqual(result["attachments"],s.input_references["2"])
            self.assertEqual(s.session_id,before)
            self.assertEqual(len(s.history),4)
            self.assertEqual(s.review_id,"secret approval")
            with self.assertRaises(ValueError):
                chat_input.fork(s,{"index":1,"edit":True})

    def test_queue_holds_original_and_checks_attachments(self):
        active=chat_input.identity("Review", [], ["first.png"])
        item=chat_input.Input("Review",None,8,False,[],["second.png"])
        self.assertNotEqual(item.key,active)
        queue=deque([item])
        chat_input.edit_queue(queue,dict(id=8,action="hold"),active)
        chat_input.edit_queue(queue,dict(id=8,action="preview",message="revised"),active)
        self.assertEqual(queue[0].message, "Review")
        self.assertEqual(queue[0].public()["editing"], "revised")
        chat_input.edit_queue(queue,dict(id=8,action="cancel"),active)
        self.assertIsNone(queue[0].editing)
        self.assertEqual(queue[0],item)
        chat_input.edit_queue(queue,dict(id=8,action="edit",message="Review"),active)
        self.assertEqual(queue[0].images,["second.png"])

    def test_panel_uses_selected_text_and_names_not_unselected_folder_contents(self):
        from oggi.agents.agents.desktop_workflow import _panel_prompt
        from oggi.agents.runtime.text import reference_paths
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"XDG_STATE_HOME":tmp, "HOME":tmp}):
            root=Path(tmp).resolve()
            for name in ("project","external"):
                (root/name).mkdir()
            source=root/"external"/"source.txt"
            source.write_text("selected material")
            (root/"external"/"second.txt").write_text("do not include")
            (root/"external"/".hidden").write_text("hidden")
            session=Session(root/"project",lambda *_:None,mode="api")
            session.turn_references=reference_paths([str(source),str(source.parent)])
            message=_panel_prompt(session,"Read this")
            self.assertIn("selected material",message)
            self.assertIn("second.txt",message)
            self.assertNotIn("do not include",message)
            self.assertNotIn(".hidden",message)
            self.assertNotIn(str(root),message)
            source.write_text("a"+chr(0)+"b")
            with self.assertRaises(ValueError):
                _panel_prompt(session,"Read again")

    def test_full_access_does_not_ask_to_approve_or_execute_a_draft(self):
        from oggi.agents.analysis_dag.plan import step
        from oggi.agents.agents.planner import prompt_spec
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{"XDG_STATE_HOME":tmp, "HOME":tmp}):
            root=Path(tmp).resolve()
            session=Session(root,lambda *_:None,mode="api")
            session.desktop_activity=True
            self.assertTrue(session.desktop_auto)
            instructions,tools,_=prompt_spec(root,native=True,automatic=True)
            self.assertNotIn("approve",tools)
            self.assertNotIn("A revised draft requires fresh consent",instructions)
            session.steps=[step("fasta-stats",["--input","a.fa","-o","out.tsv"])]
            (root/"a.fa").write_text(">a\nACGT\n")
            session.plan_mode=True
            with patch.object(session,"run_plan") as run:
                session.show_plan()
                self.assertNotIn("Proceed with",session.history[-1]["content"])
                run.assert_not_called()
                session.turn("/run")
                run.assert_called_once()
            session.permission_policy.set_mode("read_only")
            self.assertFalse(session.desktop_auto)

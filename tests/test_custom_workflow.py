from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from oggi.agents.agents.desktop_workflow import templates,prepare,workflow_nodes

class UserWorkflows(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        config=patch.dict("os.environ",{"XDG_CONFIG_HOME":temp.name})
        config.start()
        self.addCleanup(config.stop)
        self.a=dict(id="a",title="Join",detail="a",parents=[],tool="table-join",args="--input left.tsv --right right.tsv --key ID -o result.tsv")
        self.b=dict(self.a,id="b",detail="b",parents=["a"],args="--input result.tsv --right last.tsv --key ID -o final.tsv")

    def test_template_lifecycle_and_validation(self):
        data=dict(action="save",name="表格整理",nodes=[self.b,self.a])
        key=templates(data)["saved_id"]
        self.assertEqual(templates({})["items"][0]["nodes"],[self.a,self.b])
        with self.assertRaises(ValueError):templates(data)
        for bad in [dict(self.a,parents=["b"]),dict(self.a,parents=["missing"]),dict(self.a,tool="unknown")]:
            with self.assertRaises(ValueError):workflow_nodes([bad,self.b])
        templates(dict(data,id=key,name="Renamed"))
        self.assertEqual(templates({})["items"][0]["name"],"Renamed")
        self.assertEqual(templates(dict(action="delete",id=key))["items"],[])

    def test_preparation_checks_in_dependency_order_without_execution(self):
        session=SimpleNamespace(workspace=self.folder,steps=[])
        data=dict(tool="workflow:custom",nodes=[self.b,self.a])
        with self.assertRaises(ValueError):prepare(session,data,True)
        for f in ["left.tsv","right.tsv","last.tsv"]:(self.folder/f).write_text("ID\n1\n")
        report=prepare(session,data)
        self.assertFalse(report["issues"])
        self.assertIn("left.tsv",report["command"].splitlines()[0])
        self.assertEqual(session.steps,[])
        with patch("oggi.agents.agents.desktop_workflow.checkpoint.autosave"):
            session.snapshot=lambda:None
            prepare(session,data,True)
        self.assertEqual(len(session.steps),2)
        self.assertFalse((self.folder/"result.tsv").exists())

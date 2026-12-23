import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents.file_search import find_files, list_directory
from oggi.agents.agents.planner import converse


class LocalDiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name).resolve()
        env=patch.dict(os.environ,{"HOME":str(self.home),"USERPROFILE":str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("CODEX_HOME",None)
        self.workspace=self.home/"Project"/"work"
        self.workspace.mkdir(parents=True)
        self.skill=self.home/".codex"/"skills"/"sample-tool"/"SKILL.md"
        self.skill.parent.mkdir(parents=True)
        self.skill.write_text("Private instructions should stay local.")
        self.cancel=threading.Event()

    def test_home_and_exact_skill_path(self):
        for base in ("~",str(self.home),"$CODEX_HOME/skills","~/.codex/skills","../.."):
            row=find_files(self.workspace,base,["**/sample-tool/SKILL.md"],self.cancel)
            self.assertEqual(row["files"],[str(self.skill)])
            self.assertNotIn("Private instructions",str(row))
        self.assertIn(".codex"+os.sep,list_directory(self.workspace,"~")[0])
        self.assertIn("SKILL.md",list_directory(self.workspace,str(self.skill.parent))[0])
        self.assertEqual(find_files(self.workspace,"~",["sample-tool"],self.cancel)["directories"],[str(self.skill.parent)])

    def test_custom_codex_home_and_result_paths(self):
        alternate=self.home/".custom"/"skills"
        alternate.mkdir(parents=True)
        sample=alternate/"notes.md"
        sample.touch()
        (self.workspace/"data.fa").touch()
        with patch.dict(os.environ,{"CODEX_HOME":str(alternate.parent)}):
            self.assertEqual(find_files(self.workspace,"${CODEX_HOME}/skills",["*.md"],self.cancel)["files"],[str(sample)])
            self.assertEqual(find_files(self.workspace,"~",["notes.md"],self.cancel)["files"],[str(sample)])
        self.assertEqual(find_files(self.workspace,".",["*.fa"],self.cancel)["files"],["data.fa"])

    def test_planner_can_discover_external_name_without_reading_contents(self):
        results=[dict(action="find",path="~",patterns=["SKILL.md"]),
                 dict(action="list",path=str(self.skill.parent)),dict(action="reply",text="found")]
        with patch("oggi.agents.llm.provider.complete",side_effect=list(map(json.dumps,results))) as generate:
            answer,plan=converse("Locate sample-tool",[],[],self.workspace,"demo",None,self.cancel,
                                  dict(base_url="http://localhost",api_key=""))
        self.assertEqual((answer,plan),("found",None))
        messages=generate.call_args.args[-1]
        records=[m["content"].removeprefix("Tool observation:\n") for m in messages
                 if (m.get("content") or "").startswith("Tool observation:")]
        self.assertEqual(json.loads(records[0])["files"],[str(self.skill)])
        self.assertNotIn("Private instructions",str(messages))

    def test_cancel_and_limits(self):
        for i in range(85):
            (self.home/f"{i}.csv").touch()
        result=find_files(self.workspace,"~",["*.csv"],self.cancel)
        self.assertEqual(len(result["files"]),80)
        self.assertTrue(result["truncated"])
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            find_files(self.workspace,"~",["*.md"],self.cancel)
        with self.assertRaises(FileNotFoundError):
            list_directory(self.workspace,"../nonexistent")

"""Read-only tool contracts and multi-step verification."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import planner
from oggi.agents.agents.table_inspect import inspect


class ProjectTables(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()
        self.table=self.root/"data.tsv"
        self.table.write_text("cohort\tstage\tamount\nBlue\t1\t0.1\nBlue\t1\t0.2\nBlue\t2\t8\nRed\t1\tNA\n")
        self.cancel=threading.Event()

    def test_local_summaries(self):
        request=dict(path="data.tsv")
        self.assertEqual(inspect(self.root,request,self.cancel),dict(path="data.tsv",columns=["cohort","stage","amount"]))
        stats=inspect(self.root,dict(request,group_by=["cohort"],column="amount",filters=["stage=1"]),self.cancel)
        self.assertEqual((stats["total_rows"],stats["matched"]),(4,3))
        a,b=stats["groups"]
        self.assertEqual((a["sum"],a["mean"],b["missing"]),("0.3","0.15",1))
        self.assertNotIn("sum",b)
        self.assertEqual(list(self.root.iterdir()),[self.table])

    def test_invalid_paths_and_fields(self):
        nested=self.root/"nested"
        nested.mkdir()
        (nested/"external.csv").symlink_to(self.table)
        for request in [dict(path="../data.tsv"),dict(path="external.csv")]:
            with self.assertRaises(ValueError):
                inspect(nested,request,self.cancel)
        for fields in [dict(column="cohort"),dict(filters=["cohort"]),dict(group_by=["unknown"]),dict(group_by=["stage","stage"])]:
            with self.assertRaises(ValueError):
                inspect(self.root,dict(path="data.tsv",**fields),self.cancel)
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            inspect(self.root,dict(path="data.tsv",column="amount"),self.cancel)

    def test_planner_reads_columns_before_computing(self):
        responses=[dict(action="table",path="data.tsv"),
                   dict(action="table",path="data.tsv",group_by=["cohort"],column="amount",filters=["stage=1"]),
                   dict(action="reply",text="0.3")]
        with patch.object(planner.provider,"completion",side_effect=list(map(json.dumps,responses))) as model:
            result=planner.converse("Check totals",[],[],self.root,"mock",None,self.cancel,dict(base_url="http://localhost"))
        self.assertEqual(result,("0.3",None))
        self.assertIn("columns",model.call_args_list[1].args[1][-1]["content"])
        self.assertIn("0.3",model.call_args.args[1][-1]["content"])

    def test_domain_guides_loaded_only_on_demand(self):
        first=planner.prompt_spec(self.root)[0]
        self.assertNotIn(planner._GUIDES["papers"],first)
        with patch.object(planner,"lookup",return_value={"papers":[]}),patch.object(planner.provider,"completion",
                side_effect=['{"action":"sources","source":"literature","query":"title"}',"answer"]) as model:
            planner.converse("Find a paper",[],[],self.root,"mock",None,self.cancel,dict(base_url="http://localhost"))
        self.assertIn(planner._GUIDES["papers"].strip(),model.call_args.args[1][-1]["content"])

import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from oggi.agents.agents import family_design as fd
from oggi.agents.llm.context import ToolReply


class FamilyDesignTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {"HOME": temp.name, "XDG_CONFIG_HOME": temp.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.session = SimpleNamespace(mode="api", api={}, model="", workspace=self.root,
                                       history=["NOT PART OF THE DESIGN"], effort="high",
                                       cancel=threading.Event())
        self.completion = patch.object(fd.provider, "completion").start()
        self.addCleanup(patch.stopall)
        self.initial = {"goal": "Compare lineages", "reply": "Draft", "family": "XYZ",
                        "species": ["A alpha"], "inputs": ["a.faa"], "questions": [],
                        "nodes": [{"id": "b", "title": "B", "detail": "Test", "parents": ["a"]},
                                  {"id": "a", "title": "A", "detail": "Review", "parents": []}]}

    def test_offline_chinese_then_english_refinement(self):
        first = fd.turn(self.session, "家族：XYZ；物种：甲、乙；输入：a.faa；目标：比较成员差异", {})
        self.assertEqual(first["family"], "XYZ")
        self.assertEqual(first["species"], ["甲", "乙"])
        self.assertEqual(first["inputs"], ["a.faa"])
        self.assertEqual(first["goal"], "比较成员差异")
        second = fd.turn(self.session, "Remove 甲; add B beta, C gamma; inputs: b.gff3", first)
        self.assertEqual(second["species"], ["乙", "B beta", "C gamma"])
        self.assertEqual(second["inputs"], ["a.faa", "b.gff3"])
        self.assertEqual(first["species"], ["甲", "乙"])
        self.assertIn("No model", second["reply"])
        self.completion.assert_not_called()

    def test_offline_natural_language(self):
        result = fd.turn(self.session, "Study the XYZ gene family in A alpha and B beta.", {})
        self.assertEqual(result["family"], "XYZ")
        self.assertEqual(result["species"], ["A alpha", "B beta"])
        self.assertEqual(result["inputs"], [])
        self.assertTrue(result["questions"])
        result = fd.turn(self.session, "比较甲、乙中的 XYZ 基因家族", {})
        self.assertEqual(result["species"], ["甲", "乙"])

    def test_reject_cycles_unknown_parents_duplicate_ids_and_argv(self):
        for change in (dict(parents=["b"]), dict(parents=["missing"]), dict(id="b"), dict(args=["--run"])):
            data = copy.deepcopy(self.initial)
            data["nodes"][1].update(change)
            with self.assertRaises(ValueError):
                fd.validate(data)

    def test_model_is_scoped_and_does_not_mutate_previous(self):
        self.session.api = {"base_url": "https://example.invalid", "actions": ["approve"]}
        self.session.model = "test"
        (self.root / "AGENTS.md").write_text("ACTIVE GUIDANCE")
        (self.root / "private.txt").write_text("NOT SHARED")
        previous = copy.deepcopy(self.initial)
        revised = dict(previous, species=["A alpha", "B beta"])
        self.completion.return_value = json.dumps({"action": "reply", "text": json.dumps(revised)})
        result = fd.turn(self.session, "加入 B beta", previous)
        self.assertEqual(result["species"], revised["species"])
        self.assertEqual([n["id"] for n in result["nodes"]], ["a", "b"])
        self.assertEqual(self.initial, previous)
        messages = self.completion.call_args.args[1]
        self.assertEqual(len(messages), 2)
        self.assertIn("ACTIVE GUIDANCE", messages[0]["content"])
        self.assertNotIn("NOT PART", str(messages))
        self.assertNotIn("NOT SHARED", str(messages))
        self.assertNotIn("actions", self.completion.call_args.kwargs["api"])

    def test_reject_unconfirmed_inputs_and_tools(self):
        self.session.api = {"base_url": "https://example.invalid"}
        self.session.model = "test"
        for output in (json.dumps(dict(self.initial, inputs=["invented.fa"])),
                       json.dumps({"action": "approve"}), ToolReply([])):
            self.completion.return_value = output
            with self.assertRaises(ValueError):
                fd.turn(self.session, "Continue", self.initial)

    def test_explicit_names_and_paths_are_not_substrings(self):
        for value,message,field in [("豌豆","分析甜豌豆","species"),("gene.fa","输入 gene.fa.gz","inputs"),
                                    ("gene.fa",'输入 "my gene.fa"',"inputs"),("gene.fa","输入 data/gene.fa","inputs")]:
            self.assertFalse(fd._mentioned(value,message,field))
        for value,message,field in [("甜豌豆","加入甜豌豆","species"),("gene.fa","输入：gene.fa","inputs"),
                                    ("my gene.fa",'输入 "my gene.fa"',"inputs"),(r"C:\data\gene.fa",r"输入 C:\data\gene.fa","inputs")]:
            self.assertTrue(fd._mentioned(value,message,field))

    def test_cancel(self):
        self.session.cancel.set()
        with self.assertRaises(InterruptedError):
            fd.turn(self.session, "Start", {})
        self.completion.assert_not_called()

    def test_species_optional_until_selected(self):
        result = fd.turn(self.session, "MADS-box 基因家族为何扩张？", {})
        self.assertEqual(result["species"], [])
        self.assertNotIn("物种", "".join(result["questions"]))
        result = fd.turn(self.session, "物种改为甲, 乙", result)
        self.assertEqual(result["species"], ["甲", "乙"])
        result = fd.turn(self.session, "Replace species: A alpha, B beta", result)
        self.assertEqual(result["species"], ["A alpha", "B beta"])

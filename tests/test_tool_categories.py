"""The bilingual catalogue must stay synchronized with executable commands."""
import json
import unittest

from oggi.agents.tools import categories, registry


class Categories(unittest.TestCase):
    def test_covers_all_registered_tools_and_one_tree_viewer(self):
        groups = categories.catalog()
        self.assertEqual(json.loads(json.dumps(groups)), groups)
        self.assertEqual(len(groups), len({g["id"] for g in groups}))
        names = [t["name"] for g in groups for t in g["tools"] if t["kind"] == "command"]
        self.assertCountEqual(names, registry.names())
        self.assertEqual([t["name"] for g in groups for t in g["tools"] if t["kind"] == "preview"],
                         ["newick"])
        self.assertTrue({"fasta-select", "fasta-stats", "table-join", "mcscanx", "MCScanX"} <= set(names))

    def test_desktop_excludes_only_legacy_adapters(self):
        from oggi.agents.agents import desktop_info

        names = [t["name"] for g in categories.catalog(desktop=True)
                 for t in g["tools"] if t["kind"] == "command"]
        legacy = {"tbtools-plugin", "tbtools-heatmap"}
        self.assertCountEqual(names, set(registry.names()) - legacy)
        self.assertTrue({"matrix-heatmap", "table-transpose", "table-cast", "table-melt"} <= set(names))
        self.assertTrue(legacy.isdisjoint(desktop_info.query(None, "tool_status")["available"]))

    def test_bilingual_cards_and_topic_paths(self):
        paths = {"family": {"reduce", "identify", "cluster", "family-counts"},
                 "tree": {"busco", "species-tree", "newick"},
                 "synteny": {"reduce", "identify", "subcoli"}}
        for group in categories.catalog():
            self.assertTrue(group["en"] and group["zh"] and group["tools"])
            self.assertTrue(set(group["topics"]) <= paths.keys())
            for tool in group["tools"]:
                for field in ("", "input_", "output_", "purpose_"):
                    for lang in ("zh", "en"):
                        self.assertTrue(tool[field + lang].strip(), tool["name"])
                for topic in group["topics"]:
                    paths[topic].discard(tool["name"])
        self.assertFalse(any(paths.values()), paths)

    def test_workflow_preview_reuses_cli_recipes(self):
        import shlex
        from types import SimpleNamespace
        from unittest.mock import patch
        from oggi.agents.agents import desktop_workflow
        from oggi.agents.analysis_dag.recipes import recipe, KINDS
        from oggi.agents.analysis_dag.plan import validate, display
        from pathlib import Path
        session = SimpleNamespace(steps=[],workspace=Path.cwd())
        for kind in KINDS:
            args="--manifest sample.tsv -o out"
            if kind!="phylogeny":args+=" --hmm example.hmm"
            if kind!="family":args+=" --lineage data"
            expected = validate(recipe([kind,*shlex.split(args)]))
            with patch.object(desktop_workflow,"inspect_plan",return_value={"issues":[]}) as check:
                report=desktop_workflow.prepare(session,dict(tool="workflow:"+kind,args=args))
                check.assert_called_once_with(expected,session.workspace)
                self.assertEqual(report["command"].splitlines(),list(map(display,expected)))
                self.assertEqual(session.steps,[])

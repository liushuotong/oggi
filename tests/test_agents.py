import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from oggi.agents.tools import registry as tools
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.recipes import recipe
from oggi.agents.agents.conversation import Session


class AgentTests(unittest.TestCase):
    def test_catalog_classifies_every_executable_once(self):
        registered = [name for native, external in tools.GROUPS.values() for name in (*native, *external)]
        self.assertCountEqual(registered, tools.names())
        self.assertIn("oggi orthofinder", tools.catalog())
        self.assertIn("blastp", tools.catalog())

    def test_native_contracts_and_combined_handoffs(self):
        for tool in set(tools.names()) - set(tools.EXTERNAL):
            self.assertIn("usage:", tools.describe(tool))
        steps = validate(recipe(
            "combined --manifest samples.tsv --hmm F.hmm --ref R.fa --lineage plants_odb12 -o results".split()))
        self.assertEqual([s["tool"] for s in steps], ["identify", "subcoli", "busco", "species-tree", "cluster"])
        cluster = steps[-1]
        tree = steps[-2]["outputs"][0]
        self.assertEqual(cluster["args"][cluster["args"].index("--species-tree") + 1], tree)
        self.assertIn(steps[1]["outputs"][0], cluster["inputs"])

    def test_failure_stops_downstream_and_preserves_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Session(Path(tmp), lambda *args: None)
            session.turn("/add blastp -query missing -subject other -out hits")
            session.turn("/add cdhit -i hits -o clusters")
            session.turn("/run")
            record = json.loads(Path(session.result["manifest"]).read_text())
            self.assertEqual([s["status"] for s in record["steps"]], ["failed", "pending"])
            self.assertEqual(record["steps"][0]["outputs"], ["hits"])

    def test_provider_uses_help_and_reviews_before_running(self):
        calls = []
        def endpoint(url, payload, **kwargs):
            calls.append(payload["messages"][-1]["content"])
            reply = ({"action": "help", "tool": "identify"} if len(calls) == 1 else
                     {"action": "plan", "steps": [{"tool": "identify", "args": [
                         "--manifest", "asm.tsv", "--hmm", "family.hmm", "--ref", "ref.fa", "-o", "out"]}]})
            return json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]})

        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {
                "OPENAI_COMPATIBLE_BASE_URL": "http://localhost", "OPENAI_COMPATIBLE_MODEL": "test"}), \
                patch("oggi.agents.llm.provider._post_json", side_effect=endpoint):
            session = Session(Path(tmp), lambda *args: None)
            session.turn("Find the family candidates")
            self.assertIn("--evalue-hmm", calls[1])
            self.assertEqual(session.steps[0]["tool"], "identify")
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_raw_shell_and_gui_are_not_execution_targets(self):
        for tool in ("sh", "web", "agents"):
            with self.assertRaises(ValueError):
                validate([{"tool": tool, "args": []}])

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
    def test_offline_combined_recipe_and_native_preprocessing(self):
        with patch("oggi.preprocessing.reduce.prefer_native_preprocessing", return_value=True):
            steps = validate(recipe(("combined --gff-dir gff --genome-dir fasta --lineage reference_odb10 "
                                     "--offline --tree-method fasttree --hmm profile.hmm -o result").split()))
            self.assertEqual(steps, validate(steps))
            self.assertEqual(steps[0]["args"].count("--fast"), 1)
            options = {s["tool"]: s["args"] for s in steps}
            self.assertIn("--offline", options["busco"])
            self.assertIn("fasttree", options["species-tree"])
            self.assertNotIn("--offline", options["cluster"])

    def test_manifest_assembly_prefix_is_not_a_header(self):
        from oggi.inputs import load_manifest
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "samples.tsv"
            path.write_text("assembly\tpep\tbed\nassembly_01\ta.fa\ta.bed\n")
            self.assertEqual(load_manifest(path)[0]["assembly"], "assembly_01")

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

    def test_preflight_blocks_before_execution_and_preserves_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Session(Path(tmp), lambda *args: None)
            session.turn("/add blastp -query missing -subject other -out hits")
            session.turn("/add cdhit -i hits -o clusters")
            with patch("oggi.agents.execution.executor.subprocess.Popen") as launch:
                session.turn("/run")
                launch.assert_not_called()
            record = json.loads(Path(session.result["manifest"]).read_text())
            self.assertEqual([s["status"] for s in record["steps"]], ["blocked", "pending"])
            self.assertEqual(record["steps"][0]["outputs"], ["hits"])
            self.assertEqual(record["status"], "blocked")
            self.assertTrue(session.steps)
            self.assertIn("Missing input: missing", record["steps"][0]["error"])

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

    def test_help_works_without_any_skill_resources(self):
        with patch("importlib.resources.files", side_effect=AssertionError("skill read")), \
                patch.object(tools.shutil, "which", return_value=None):
            for name in tools.EXTERNAL:
                self.assertIn("not installed", tools.describe(name))
            self.assertIn("-query", tools.describe("blastp"))

    @patch("shutil.which", return_value="/bin/tool")
    def test_check_uses_upstream_files_and_blocks_a_missing_late_input(self, _which):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "gff").mkdir()
            (root / "genomes").mkdir()
            (root / "refs.fa").touch()
            messages = []
            session = Session(root, lambda ev, payload: messages.append(payload))
            session.turn("/add reduce --gff-dir gff --genome-dir genomes -o prepared")
            session.turn("/add identify --manifest ./prepared/assembly_manifest.tsv --ref refs.fa --hmm F.hmm -o hits")
            session.turn("/check")
            report = messages[-1]["item"]["text"]
            self.assertIn("Step 2 uses output from step(s) 1", report)
            self.assertIn("Missing input: F.hmm", report)
            self.assertFalse((root / ".oggi").exists())
            with patch("oggi.agents.execution.executor.subprocess.Popen") as launch:
                session.turn("/run")
                launch.assert_not_called()
            self.assertEqual([s["status"] for s in session.result["steps"]], ["pending", "blocked"])
            (root / "F.hmm").touch()
            session.turn("/check")
            self.assertIn("Plan check: ready", messages[-1]["item"]["text"])

    def test_planner_observes_readiness_before_replying(self):
        observations = []
        def endpoint(url, payload, **kwargs):
            observations.append(payload["messages"][-1]["content"])
            action = ({"action": "check", "steps": [{"tool": "reduce", "args":
                      ["--gff-dir", "gff", "--genome-dir", "genomes", "-o", "out"]}]}
                      if len(observations) == 1 else {"action": "reply", "text": "Missing inputs."})
            return json.dumps({"choices": [{"message": {"content": json.dumps(action)}}]})
        with tempfile.TemporaryDirectory() as tmp, patch.dict("os.environ", {
                "OPENAI_COMPATIBLE_BASE_URL": "http://localhost", "OPENAI_COMPATIBLE_MODEL": "test"}), \
                patch("oggi.agents.llm.provider._post_json", side_effect=endpoint):
            session = Session(Path(tmp), lambda *args: None)
            session.turn("Check my inputs")
            self.assertIn("Missing input: gff", observations[-1])
            self.assertFalse(session.steps)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_raw_shell_and_gui_are_not_execution_targets(self):
        for tool in ("sh", "web", "agents"):
            with self.assertRaises(ValueError):
                validate([{"tool": tool, "args": []}])

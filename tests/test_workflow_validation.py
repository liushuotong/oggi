"""Regression checks at the boundaries between the terminal and the analysis tools."""
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

import oggi
from oggi.agents.agents.conversation import Session
from oggi.agents.agents.interpretation import count_matrix_summary
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.readiness import inspect_plan
from oggi.agents.llm import chatgpt
from oggi.agents.llm.context import ModelContext


class WorkflowValidationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()

    def test_manifest_relative_paths_and_missing_dependencies(self):
        data = self.root / "input"
        data.mkdir()
        (data / "a.fa").touch()
        (data / "a.hmm").touch()
        manifest = data / "samples.tsv"
        manifest.write_text("\ufeffassembly\tpep\tbed\nassembly1\ta.fa\ta.bed\n", encoding="utf-8")
        steps = validate([dict(tool="identify", args=[
            "--manifest", "input/samples.tsv", "--hmm", "input/a.hmm", "-o", "hits"])])
        with patch("shutil.which", return_value=None):
            errors = inspect_plan(steps, self.root)["issues"]
            self.assertTrue(any("hmmsearch" in e["message"] for e in errors))
            self.assertTrue(any("Missing bed" in e["message"] for e in errors))
        (data / "a.bed").touch()
        with patch("shutil.which", return_value="/bin/hmmsearch"):
            self.assertEqual(inspect_plan(steps, self.root)["status"], "ready")
        (self.root / "a.fa").touch()
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            oggi.load_manifest(manifest, workspace=self.root)
        manifest.write_text("assembly\tpep\tbed\nA\ta.fa\n")
        with self.assertRaisesRegex(ValueError, "line 2"):
            oggi.load_manifest(manifest)

    def test_existing_late_output_blocks_before_alignment(self):
        (self.root / "input.fa").touch()
        (self.root / "tree.svg").touch()
        steps = validate([dict(tool="mafft", args=["input.fa"], stdout="new/a.fa"),
                          dict(tool="FastTree", args=["new/a.fa"], stdout="new/t.nwk"),
                          dict(tool="figure", args=["gene-tree", "--input", "new/t.nwk", "-o", "tree.svg"])])
        with patch("shutil.which", return_value="/bin/tool"):
            report = inspect_plan(steps, self.root)
        self.assertEqual([e["step"] for e in report["issues"]], [3])
        self.assertEqual(report["depends_on"], [[], [1], [2]])

    def test_failed_reduce_keeps_complete_manifest_and_protects_inputs(self):
        gff, genome, out = [self.root / name for name in ("gff", "genome", "out")]
        for folder in (gff, genome, out):
            folder.mkdir()
        (gff / "A.gff").touch()
        (genome / "A.fa").touch()
        manifest = out / "assembly_manifest.tsv"
        manifest.write_text("previous\n")
        args = oggi.command_parser("reduce").parse_args(
            ["--gff-dir", str(gff), "--genome-dir", str(genome), "-o", str(out)])
        with patch("oggi.preprocessing.reduce._run_reduce_agat", side_effect=OSError("failed")):
            with self.assertRaises(OSError):
                oggi.run_reduce(args)
        self.assertEqual(manifest.read_text(), "previous\n")
        self.assertEqual(list(out.iterdir()), [manifest])
        args.output = str(gff)
        with self.assertRaisesRegex(ValueError, "separate"):
            oggi.run_reduce(args)

    def test_panel_separates_zero_and_unassessed(self):
        (self.root / "members").write_text("locus1\tA\n")
        (self.root / "assessed").write_text("assembly\nA\nB\n")
        (self.root / "panel").write_text("assembly\nB\nC\nA\n")
        out = self.root / "matrix"
        args = oggi.command_parser("family-counts").parse_args([
            "--members", str(self.root / "members"), "--assessed-manifest", str(self.root / "assessed"),
            "--panel-manifest", str(self.root / "panel"), "-o", str(out)])
        args.func(args)
        self.assertEqual(out.read_text().splitlines(), ["Family\tB\tC\tA", "Family\t0\tNA\t1"])
        summary = count_matrix_summary(out)
        self.assertEqual(summary["unassessed_assemblies"], ["C"])
        self.assertEqual(summary["assessed_assemblies"], 2)
        self.assertEqual(summary["core_families_in_panel"], 0)

    def test_mcscanx_labels_and_shared_ids(self):
        from oggi.synteny.mcscanx import bed_to_gff_for_mcscanx
        a, b = self.root / "a.bed", self.root / "b.bed"
        a.write_text("01\t10\t100\t0001\n")
        b.write_text("01\t11\t110\tNA\n")
        out = Path(bed_to_gff_for_mcscanx(a, b))
        self.assertEqual(out.read_text().splitlines(), ["aa_01\t0001\t10\t100", "bb_01\tNA\t11\t110"])
        b.write_text("01\t11\t110\t0001\n")
        with self.assertRaisesRegex(ValueError, "unique"):
            bed_to_gff_for_mcscanx(a, b)

    def test_failed_replanning_invalidates_existing_confirmation(self):
        session = Session(self.root, lambda *_: None, mode="api")
        session.model = ""
        session.turn("/add reduce --gff-dir . --genome-dir . -o other")
        self.assertIsNotNone(session.review_id)
        session.turn("/plan 改用新目录")
        with patch.object(session, "run_plan") as run:
            session.turn("/run")
            run.assert_not_called()
        with self.assertRaises(ValueError):
            session.turn("/add identify --he")

    def test_chatgpt_missing_usage_does_not_repeat_last_measurement(self):
        context = ModelContext()
        for usage in ({"input_tokens": 64, "input_tokens_details": {"cached_tokens": 16}}, {}):
            event = {"type": "response.completed", "response": {
                "status": "completed", "usage": usage, "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": "done"}]}]}}
            stream = io.BytesIO(("data: " + json.dumps(event) + "\n\n").encode())
            with patch.object(chatgpt, "_open", return_value=stream):
                chatgpt.completion([], "fixture", threading.Event(), observe_usage=context.observe_usage)
        self.assertIsNone(context.last_usage)
        self.assertEqual(context.usage(), {"requests": 1, "hit": 16, "miss": 48})

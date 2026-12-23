"""TBtools packages are data until the user approves a plan."""
from io import BytesIO
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from oggi.plugins import tbtools_plugins as plugins


class TBtoolsPlugins(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.store = self.work / "installed"
        self.package = self.work / "Line Count.plugin"
        for key, val in (("_store", self.store), ("runtime", None)):
            mock = patch.object(plugins, key, return_value=val)
            mock.start()
            self.addCleanup(mock.stop)

    def pack(self, extra=None, entry="Plugin/PluginInject.class"):
        jar = BytesIO()
        with zipfile.ZipFile(jar, "w") as z:
            z.writestr(entry, b"not executable")
        with zipfile.ZipFile(self.package, "w") as z:
            z.writestr("Line Count/main.jar", jar.getvalue())
            z.writestr("Line Count/lib/extra.jar", b"lib")
            z.writestr("Line Count/MenuConfig.ini", b"Data")
            if extra is not None:
                z.writestr(extra, b"extra")

    def test_lifecycle(self):
        self.pack()
        with patch.object(plugins.subprocess, "run") as launch:
            self.assertEqual(plugins.manage("install", self.package, self.work)["items"], ["Line Count"])
            self.assertEqual((self.store / "Line Count/lib/extra.jar").read_bytes(), b"lib")
            with self.assertRaises(ValueError):
                plugins.manage("install", self.package, self.work)
            launch.assert_not_called()
        with self.assertRaisesRegex(ValueError, "Unknown plugin action"):
            plugins.manage("open", "Line Count", self.work)
        self.assertEqual(plugins.manage("remove", "Line Count", self.work)["items"], [])
        self.assertTrue(self.package.exists())

    def test_invalid_archive(self):
        link = zipfile.ZipInfo("Line Count/link")
        link.external_attr = stat.S_IFLNK << 16
        for extra in ("Line Count/../../outside", "C:/outside", "Line Count/..\\outside",
                      "/tmp/outside", "Line Count/second.jar", link):
            with self.subTest(extra=extra):
                self.pack(extra)
                with self.assertRaises(ValueError):
                    plugins.manage("install", self.package, self.work)
                self.assertEqual(list(self.store.iterdir()), [])
        self.pack(entry="Other.class")
        with self.assertRaisesRegex(ValueError, "PluginInject"):
            plugins.manage("install", self.package, self.work)

    def test_only_managed_plugins(self):
        (self.store / "personal").mkdir(parents=True)
        for path in ["personal", "..", str(self.work)]:
            with self.assertRaises(ValueError):
                plugins.manage("remove", path, self.work)
        self.assertTrue((self.store / "personal").is_dir())

    def test_plan_tracks_pipeline_and_rejects_overwrite(self):
        from oggi.agents.analysis_dag.plan import validate
        from oggi.agents.analysis_dag.readiness import inspect_plan
        jar = self.work / "tbtools.jar"
        with zipfile.ZipFile(jar, "w") as z:
            z.writestr("biocjava/rpc/handler/TableToolsHandler.class", b"")
        (self.work/"in.tsv").write_text("ID\ta\na\t1\n")
        steps = validate([{"tool":"tbtools-plugin",
                           "args":["--plugin", name, "--input", src, "-o", dst]}
                          for name, src, dst in [("TableTools.melt","in.tsv","long.tsv"),
                                                 ("TableTools.castLongToWide","long.tsv","out.tsv")]])
        self.assertEqual(steps[0]["outputs"], steps[1]["inputs"])
        with patch.object(plugins, "runtime", return_value=(Path("java"), jar)):
            self.assertFalse(inspect_plan(steps, self.work)["issues"])
            (self.work/"out.tsv").write_text("keep")
            self.assertTrue(inspect_plan(steps, self.work)["issues"])
            self.assertEqual((self.work/"out.tsv").read_text(), "keep")
            steps[1]["args"][-1] = "../outside.tsv"
            self.assertTrue(inspect_plan(steps, self.work)["issues"])

    def test_selection_cannot_be_silently_skipped(self):
        import json
        import threading
        from oggi.agents.agents import planner
        choices = [json.dumps({"action":"plan","steps":[{"tool":"fasta-stats",
                    "args":["--input","ab.fa","-o","stats.tsv"]}]}),
                   json.dumps({"action":"ask","text":"Which TSV?"})]
        with patch.object(planner.provider, "completion", side_effect=choices) as model:
            answer, decision = planner.converse('Use plugins\n{"tbtools_plugins":["Line Count"]}',
                [], [], self.work, "test", None, threading.Event(), api={"base_url":"test"},
                plan_only=True, workflow=True)
        self.assertIn("selected TBtools plugins",str(model.call_args.args[1]))
        self.assertEqual((answer, decision), ("Which TSV?", "ask"))

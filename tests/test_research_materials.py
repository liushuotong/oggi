"""Desktop research materials: explicit selection, filtering and approval integrity."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from oggi.agents.agents.conversation import Session
from oggi.agents.research import cycle, desktop, pipeline


class ResearchMaterialTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        home = Path(sandbox.name).resolve()
        self.root = home / "project"
        self.external = home / "other project"
        self.root.mkdir()
        self.external.mkdir()
        environment = patch.dict(os.environ, {
            "HOME": str(home), "USERPROFILE": str(home), "XDG_CONFIG_HOME": str(home / "config"),
            "XDG_STATE_HOME": str(home / ".local" / "state"),
        }, clear=True)
        environment.start()
        self.addCleanup(environment.stop)

    def test_folder_preview_lists_names_only_and_selects_only_individual_files(self):
        nested = self.external / "nested"
        nested.mkdir()
        source = nested / "说明.md"
        source.write_text("unpublished material", encoding="utf-8")
        table = self.external / "data.tsv"
        table.write_text("A\tB\n1\t2\n")
        (nested / ".hidden.md").write_text("hidden")
        (nested / "credentials.json").write_text("{}")
        (nested / "ignore.bin").write_bytes(b"\x00")
        if os.name != "nt":
            (nested / "cycle").symlink_to(self.external)
            (nested / "link.txt").symlink_to(source)
        result = desktop.material_catalog(self.root, [str(self.external), str(table), str(nested)])
        rows = {x["path"]: x for x in result["materials"]}
        self.assertEqual(set(rows), {str(source), str(table)})
        self.assertFalse(rows[str(source)]["selected"])
        self.assertTrue(rows[str(table)]["selected"])
        self.assertTrue(rows[str(table)]["external"])
        self.assertFalse(result["truncated"])
        self.assertGreaterEqual(result["skipped"], 3)
        self.assertNotIn("unpublished material", str(result))

    def test_more_than_eight_files_deduplication_and_cumulative_budget(self):
        paths = []
        for index in range(10):
            folder = self.external / str(index)
            folder.mkdir()
            name = folder / "example.txt"
            name.write_text(str(index))
            paths.append(str(name))
        packet = dict(files=paths + paths, source_references=paths)
        found = desktop._sources(self.root, packet)
        self.assertEqual(list(found.values()), list(map(str, range(10))))
        self.assertNotIn(str(self.external), str(found))
        Path(paths[0]).write_text("a" * 96000)
        with self.assertRaisesRegex(ValueError, "96 KB"):
            desktop._sources(self.root, packet)

    def test_external_grants_are_exact_and_policy_checked(self):
        name = self.external / "source.txt"
        name.write_text("test")
        for references in ([], [str(self.external)], [str(self.root / "source.txt")]):
            with self.assertRaises(ValueError):
                desktop._sources(self.root, dict(files=[str(name)], source_references=references))
        request = dict(files=[str(name)], source_references=[str(name)])
        policy = Mock()
        policy.require.side_effect = PermissionError("denied")
        with self.assertRaises(PermissionError):
            desktop._sources(self.root, request, policy)
        policy.require.assert_called_once_with("read", name.as_posix())
        name.write_text("token=example-password")
        with self.assertRaises(ValueError):
            desktop._sources(self.root, request)
        if os.name != "nt":
            other = self.external / "other.txt"
            other.write_text("new")
            name.unlink()
            name.symlink_to(other)
            with self.assertRaises(ValueError):
                desktop._sources(self.root, request)

    def test_draft_preserves_explicit_checklist_and_approval_for_external_visuals(self):
        (self.root / "unchecked.csv").write_text("x,y\n1,2\n")
        chosen = self.external / "chosen.txt"
        chosen.write_text("chosen source")
        image = self.external / "figure.png"
        image.write_bytes(b"test bytes")
        session = Session(self.root, lambda *_: None, mode="api")
        session.api = dict(model="example", provider="openai", api_key="", base_url="http://localhost/v1")
        session.model = "example"
        names = [str(chosen), str(image)]
        request = dict(files=names, source_references=names, message="使用项目材料，排除 unchecked.csv")
        with patch.object(desktop, "_ask", side_effect=AssertionError("no network for drafts")):
            public = cycle.create_draft(session, request)["active_draft"]
            job = pipeline.load_draft(self.root, public["draft_id"])
            self.assertEqual([s["text"] for s in job["sources"]], ["chosen source"])
            self.assertEqual(job["visual_files"], [str(image)])
            self.assertNotIn(str(self.external), str(job["sources"]))
            self.assertEqual(pipeline.plan_token(job, self.root), public["approval_token"])
            image.write_bytes(b"changed")
            self.assertNotEqual(pipeline.plan_token(job, self.root), public["approval_token"])
            with self.assertRaises(ValueError):
                desktop.visual_file(self.root, str(image))

    def test_private_screenshot_requires_app_path_and_explicit_selection(self):
        folder = desktop.checkpoint.store().parent / "screenshots"
        folder.mkdir(parents=True)
        shot = folder / ("a" * 32 + ".png")
        shot.write_bytes(b"synthetic")
        self.assertTrue(desktop.material_catalog(self.root, [str(shot)])["materials"][0]["selected"])
        with self.assertRaises(ValueError):
            desktop.visual_file(self.root, str(shot))
        with patch.object(desktop.provider, "_screenshot_data", return_value=["cG5n"]) as load:
            self.assertEqual(desktop.visual_file(self.root, str(shot), [str(shot)])[1], b"png")
            load.assert_called_once_with([str(shot)])

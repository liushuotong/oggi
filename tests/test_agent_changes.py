"""Offline tests for workspace claims, per-turn text diffs and guarded restore."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.llm.context import ToolReply
from oggi.agents.runtime import changes
from oggi.agents.tools import workspace_tools


class FileChanges(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve() / "project"
        self.root.mkdir()
        env = patch.dict(os.environ, {"HOME":temporary.name, "XDG_CONFIG_HOME":temporary.name,
                                      "XDG_STATE_HOME":temporary.name, "OGGI_AGENT_PROVIDER":"api"})
        env.start()
        self.addCleanup(env.stop)
        self.events = []
        self.s = self.session()

    def session(self):
        session = Session(self.root, lambda k, v: self.events.append((k, v)), mode="api")
        session.desktop_activity = True
        session.api = {"base_url":"http://localhost", "api_key":""}
        session.model = "mock"
        return session

    def call(self, action="list", key=None, session=None, busy=False):
        s = session or self.s
        return changes.handle(s, dict(session=s.session_id, workspace=str(self.root), id=key, action=action),
                              busy=busy)

    def write(self, path, value, session=None):
        s = session or self.s
        return workspace_tools.execute("write_file", {"path":path, "content":value},
                                       self.root, s.cancel, "test")

    def model_turn(self, *ops):
        batch = ToolReply([{"id":str(i), "type":"function",
                            "function":{"name":op, "arguments":json.dumps(args)}}
                           for i,(op,args) in enumerate(ops)])
        with patch("oggi.agents.llm.provider.completion", side_effect=[batch, "Done"]):
            self.s.turn("Edit the file")

    def test_turn_net_diff_restore_per_file_and_restart(self):
        path = self.root / "示例.txt"
        path.write_bytes(b"before\r\n")
        path.chmod(0o755)
        self.model_turn(("write_file", {"path":path.name,"content":"middle\r\n"}),
                        ("edit_file", {"path":path.name,"old_string":"middle","new_string":"after"}),
                        ("write_file", {"path":"empty.txt","content":""}))
        resumed = self.session()
        resumed.session_id = self.s.session_id
        rows = self.call(session=resumed)["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["number"] for r in rows}, {1})
        entry = next(r for r in rows if r["path"] == path.name)
        detail = self.call("diff",entry["id"],session=resumed)["detail"]
        self.assertIn("-before",detail["diff"])
        self.assertIn("+after",detail["diff"])
        self.assertNotIn("middle",detail["diff"])
        self.assertTrue(detail["current"])
        self.assertIn("restored",self.call("undo",entry["id"],session=resumed))
        self.assertEqual(path.read_bytes(),b"before\r\n")
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o755)
        self.assertTrue((self.root / "empty.txt").is_file())
        created = next(r for r in rows if r["created"])
        self.assertIn("restored",self.call("undo",created["id"]))
        self.assertFalse((self.root / "empty.txt").exists())
        self.assertIn("error",self.call("undo",created["id"]))

    def test_undo_rejects_later_edits_and_another_chat(self):
        path = self.root / "notes"
        with changes.turn(self.s):
            self.write("notes","generated")
        key = self.call()["items"][0]["id"]
        self.assertIn("error",self.call("diff",key,session=self.session()))
        self.assertIn("error",self.call("undo",key,busy=True))
        self.s.permission_policy.set_mode("read_only")
        self.assertIn("error",self.call("undo",key))
        self.s.permission_policy.set_mode("open")
        path.write_text("edited by user")
        self.assertFalse(self.call("diff",key)["detail"]["current"])
        self.assertIn("error",self.call("undo",key))
        self.assertEqual(path.read_text(),"edited by user")
        sibling = self.root / "other"
        sibling.write_text("generated")
        os.replace(sibling,path)
        self.assertIn("error",self.call("undo",key))
        if os.name != "nt":
            path.rename(sibling)
            path.symlink_to(sibling)
            self.assertIn("error",self.call("undo",key))
            self.assertEqual(sibling.read_text(),"generated")

    def test_consecutive_undo_only_in_order(self):
        first = ("write_file", {"path":"file","content":"first"})
        second = ("write_file", {"path":"file","content":"second"})
        self.model_turn(first)
        self.model_turn(second)
        newer,older = self.call()["items"]
        self.assertIn("error",self.call("undo",older["id"]))
        self.assertIn("restored",self.call("undo",newer["id"]))
        self.assertEqual((self.root / "file").read_text(),"first")
        self.assertIn("restored",self.call("undo",older["id"]))
        self.assertFalse((self.root / "file").exists())

    def test_identical_write_and_edit_preserve_original_undo(self):
        path = self.root / "file"
        path.write_bytes(b"original\r\n")
        with changes.turn(self.s):
            self.write("file", "A\r\n")
        version = changes._version(path)
        rows = self.call()["items"]
        with changes.turn(self.s):
            duplicate = self.write("file", "A\r\n")
            edit = workspace_tools.execute("edit_file", {"path":"file", "old_string":"A", "new_string":"A"},
                                           self.root, self.s.cancel, "test")
        self.assertTrue(duplicate["unchanged"])
        self.assertNotIn("backup", duplicate)
        self.assertEqual(edit["replacements"], 0)
        self.assertEqual(changes._version(path), version)
        self.assertEqual(self.call()["items"], rows)
        self.assertIn("restored", self.call("undo", rows[0]["id"]))
        self.assertEqual(path.read_bytes(), b"original\r\n")

    def test_undo_through_net_zero_turns_and_an_intervening_real_edit(self):
        path = self.root / "file"
        path.write_text("original")
        with changes.turn(self.s):
            self.write("file", "A")
        first = self.call()["items"][0]["id"]
        for middle in ("B", "C"):
            with changes.turn(self.s):
                self.write("file", middle)
                self.write("file", "A")
        self.assertEqual([item["id"] for item in self.call()["items"]], [first])
        self.assertTrue(self.call("diff", first)["detail"]["current"])
        with changes.turn(self.s):
            self.write("file", "D")
        second = self.call()["items"][0]["id"]
        self.assertIn("error", self.call("undo", first))
        self.assertIn("restored", self.call("undo", second))
        self.assertEqual(path.read_text(), "A")
        self.assertIn("restored", self.call("undo", first))
        self.assertEqual(path.read_text(), "original")

    def test_external_replacement_breaks_net_zero_chain_even_with_same_bytes(self):
        path = self.root / "file"
        with changes.turn(self.s):
            self.write("file", "A")
        key = self.call()["items"][0]["id"]
        replacement = self.root / "user-copy"
        replacement.write_text("A")
        os.replace(replacement, path)
        with changes.turn(self.s):
            self.write("file", "B")
            self.write("file", "A")
        self.assertFalse(self.call("diff", key)["detail"]["current"])
        self.assertIn("error", self.call("undo", key))
        self.assertEqual(path.read_text(), "A")

    def test_identical_write_still_checks_live_and_stale_conflicts(self):
        other = self.session()
        with changes.turn(self.s):
            self.write("file", "A")
            with changes.turn(other), self.assertRaises(changes.Conflict):
                self.write("file", "A", other)
        with changes.turn(other):
            with changes.turn(self.s):
                self.write("file", "B")
            with self.assertRaises(changes.Conflict):
                self.write("file", "B", other)
        self.assertEqual((self.root / "file").read_text(), "B")

    def test_overlap_and_release_after_error(self):
        other = self.session()
        with self.assertRaises(RuntimeError):
            with changes.turn(self.s):
                self.write("file", "first")
                with changes.turn(other):
                    with self.assertRaises(changes.Conflict):
                        self.write("file", "second", other)
                with changes.turn(other), self.assertRaises(changes.Conflict):
                    workspace_tools.execute("run_command",{"argv":[sys.executable,"-c","pass"]},
                                            self.root,other.cancel,"test")
                if os.name != "nt":
                    with changes.turn(other):
                        self.write("different","ok",other)
                raise RuntimeError("turn interrupted")
        self.assertTrue(any(k == "desktop_error" for k, _ in self.events))
        self.assertEqual((self.root / "file").read_text(),"first")
        with changes.turn(other):
            self.write("file","second",other)
        self.assertEqual((self.root / "file").read_text(),"second")

    def test_closed_writer_cannot_be_clobbered_by_older_turn(self):
        other = self.session()
        with changes.turn(self.s):
            with changes.turn(other):
                self.write("file", "other",other)
            with self.assertRaises(changes.Conflict):
                self.write("file","stale")
        self.assertEqual((self.root / "file").read_text(),"other")

    def test_distinct_process_observes_project_claim(self):
        code = """from oggi.agents.runtime import changes
from pathlib import Path
import sys
try:
    with changes.mutation(Path(sys.argv[1])):
        print("acquired")
except changes.Conflict:
    print("blocked")
"""
        def claim():
            return subprocess.check_output([sys.executable,"-B","-c",code,str(self.root)],
                                           cwd=Path(__file__).resolve().parents[1],timeout=10,text=True).strip()
        with changes.turn(self.s):
            self.write("locked","x")
            self.assertEqual(claim(),"blocked")
        self.assertEqual(claim(),"acquired")

    def test_failed_replace_has_no_phantom_edit(self):
        path = self.root / "x"
        path.write_text("source")
        with changes.turn(self.s), patch.object(os, "replace", side_effect=OSError("failure")):
            with self.assertRaises(OSError):
                self.write("x", "not committed")
        self.assertEqual(self.call()["items"],[])
        self.assertEqual(path.read_text(),"source")

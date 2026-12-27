import json
import os
import sqlite3
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.runtime.goals import GoalController, judge, validate_verdict
from oggi.agents.runtime.permissions import PermissionPolicy
from oggi.agents.runtime.store import RuntimeStore
from oggi.agents.runtime.text import externalize, read_text


class RuntimeStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "workspace"
        self.root.mkdir()
        env = patch.dict(os.environ, {"XDG_STATE_HOME": temp.name}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.store = RuntimeStore(self.root)
        self.session = "a" * 32

    def test_events_and_inbox_are_idempotent_and_sync_after_disconnect(self):
        first = self.store.append("progress", {"value": 1}, session=self.session, event_id="event-one")
        duplicate = self.store.append("progress", {"value": 1}, session=self.session, event_id="event-one")
        self.assertEqual(first, duplicate)
        with self.assertRaises(ValueError):
            self.store.append("progress", {"value": 2}, session=self.session, event_id="event-one")
        second = self.store.append("progress", {"value": 2}, session=self.session)
        self.assertEqual([row["seq"] for row in self.store.events(after=first["seq"])], [second["seq"]])
        message = self.store.send(self.session, "completed", session=self.session,
                                  sender="agent-one", message_id="message-one")
        self.assertEqual(self.store.send(self.session, "completed", session=self.session,
                                         sender="agent-one", message_id="message-one"), message)
        synced = self.store.sync(after=first["seq"], recipient=self.session)
        self.assertEqual(synced["cursor"], second["seq"])
        self.assertEqual([row["message_id"] for row in synced["messages"]], ["message-one"])
        self.assertEqual(self.store.ack(["message-one"], "someone-else"), 0)
        self.assertEqual(self.store.ack(["message-one"], self.session), 1)
        self.assertEqual(self.store.inbox(self.session, unread_only=True), [])
        self.assertNotIn("messages", self.store.sync(after=0, recipient=self.session, include_messages=False))
        other = self.store.send("b" * 32, "other", session=self.session)
        self.assertEqual(self.store.unread_counts()[ "b" * 32 ], 1)
        self.assertEqual(self.store.unread_counts().get(self.session, 0), 0)

    def test_concurrent_event_writers_keep_unique_cursors(self):
        barrier = threading.Barrier(4)
        def write(index):
            barrier.wait()
            self.store.append("parallel", {"index": index}, session=self.session)
        threads = [threading.Thread(target=write, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        rows = self.store.events()
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({row["seq"] for row in rows}), 4)

    def test_open_is_default_and_suspends_saved_rules_only_while_active(self):
        policy = PermissionPolicy(self.store)
        self.assertEqual(policy.load()["mode"], "open")
        policy.set_mode("standard")
        policy.add_rule("execute", "*", "deny")
        policy.add_rule("external", "*", "review")
        self.assertEqual(PermissionPolicy(self.store).load()["mode"], "standard")
        policy.set_mode("open")
        for action in ("read", "external", "delegate", "execute"):
            result = policy.require(action, "demo")
            self.assertEqual(result["decision"], "allow")
            self.assertIsNone(result["rule"])
        policy.set_mode("standard")
        self.assertEqual(policy.decide("execute", "demo")["decision"], "deny")
        self.assertEqual(policy.decide("external", "demo")["decision"], "review")

    def test_execution_options_are_scoped_and_validated(self):
        from types import SimpleNamespace
        from oggi.agents.runtime.desktop import handle

        policy = PermissionPolicy(self.store)
        session = SimpleNamespace(runtime=self.store, session_id=self.session, workspace=self.root,
                                  permission_policy=policy)
        defaults = {"auto_execute": True, "max_auto_fix": 3, "max_tool_steps": 60}
        self.assertEqual(policy.options(), defaults)
        with patch.object(self.store, "inbox", side_effect=AssertionError):
            initial = handle(session, {"action": "get_execution_options"})
            self.assertEqual(initial["mode"], "open")
            self.assertEqual(initial["execution_options"], defaults)
        command = {"action": "set_execution_options", "session": self.session, "workspace": str(self.root)}
        result = handle(session, {**command, "options": {"auto_execute": False, "max_auto_fix": 0}})
        saved = {**defaults, "auto_execute": False, "max_auto_fix": 0}
        self.assertEqual(result["execution_options"], saved)
        saved["max_tool_steps"] = 20
        handle(session, {**command, "options": {"max_tool_steps": 20}})
        for malformed in [None, {}, {"mode": "open"}, {"auto_execute": 1}, {"max_auto_fix": True},
                          {"max_auto_fix": -1}, {"max_auto_fix": 101}, {"max_tool_steps": 0},
                          {"max_tool_steps": 1001}, {"max_tool_steps": "20"}]:
            with self.subTest(options=malformed), self.assertRaises(ValueError):
                handle(session, {**command, "options": malformed})
        with self.assertRaises(ValueError):
            handle(session, {**command, "workspace": "other", "options": {"auto_execute": True}})
        self.assertEqual(PermissionPolicy(RuntimeStore(self.root)).options(), saved)
        other = self.root / "other"
        other.mkdir()
        self.assertEqual(PermissionPolicy(RuntimeStore(other)).options(), defaults)

    def test_permissions_follow_last_matching_rule_and_read_only_mode(self):
        policy = PermissionPolicy(self.store)
        policy.set_mode("standard")
        self.assertEqual(policy.decide("read", "notes.md")["decision"], "allow")
        self.assertEqual(policy.decide("execute", "mafft")["decision"], "review")
        policy.add_rule("execute", "*", "deny")
        policy.add_rule("execute", "mafft", "allow")
        self.assertEqual(policy.decide("execute", "mafft")["decision"], "allow")
        with self.assertRaises(PermissionError):
            policy.require("execute", "blastp", approved=True)
        policy.set_mode("read_only")
        with self.assertRaises(PermissionError):
            policy.require("execute", "mafft", approved=True)
        policy.add_rule("external", "literature", "review")
        with self.assertRaisesRegex(PermissionError, "人工权限确认"):
            policy.require("external", "literature")
        saved = PermissionPolicy(self.store).load()
        self.assertEqual(saved["mode"], "read_only")
        self.assertEqual(len(saved["rules"]), 3)

    def test_legacy_runtime_tables_gain_lease_and_machine_check_columns(self):
        path = self.root / "legacy.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript("""
                CREATE TABLE agents (id TEXT PRIMARY KEY,session TEXT NOT NULL,task TEXT NOT NULL,status TEXT NOT NULL,
                    report TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '',attempt INTEGER NOT NULL DEFAULT 0,
                    created_ms INTEGER NOT NULL,updated_ms INTEGER NOT NULL);
                CREATE TABLE goals (id TEXT PRIMARY KEY,session TEXT NOT NULL,objective TEXT NOT NULL,criterion TEXT NOT NULL,
                    status TEXT NOT NULL,turn_limit INTEGER,turns INTEGER NOT NULL DEFAULT 0,verdict TEXT NOT NULL DEFAULT '',
                    created_ms INTEGER NOT NULL,updated_ms INTEGER NOT NULL);
                INSERT INTO agents(id,session,task,status,created_ms,updated_ms) VALUES
                    ('legacy-agent','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','legacy','running',1,1);
                INSERT INTO goals(id,session,objective,criterion,status,created_ms,updated_ms) VALUES
                    ('legacy-goal','aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa','objective','criterion','active',1,1);
            """)
        store = RuntimeStore(self.root, path=path)
        self.assertEqual(store.goal("legacy-goal")["machine_checks"], [])
        self.assertEqual(store.recover_agents(), 1)
        self.assertEqual(store.agent("legacy-agent")["status"], "paused")

    def test_interrupted_agents_recover_only_after_lease_expiry(self):
        agent = self.store.create_agent("inspect source", session=self.session)
        running = self.store.update_agent(agent["id"], status="running")
        other_process = RuntimeStore(self.root)
        self.assertEqual(other_process.recover_agents(), 0)
        self.assertEqual(self.store.agent(agent["id"])["status"], "running")
        self.assertTrue(self.store.heartbeat_agent(agent["id"], now=running["heartbeat_ms"] + 10000))
        self.assertEqual(other_process.recover_agents(now=running["heartbeat_ms"] + 15000), 0)
        self.assertEqual(other_process.recover_agents(now=running["heartbeat_ms"] + 31000), 1)
        paused = self.store.agent(agent["id"])
        self.assertEqual((paused["status"], paused["owner"]), ("paused", ""))
        with self.assertRaisesRegex(ValueError, "lease changed"):
            self.store.update_agent(agent["id"], status="failed", error="late failure")
        self.assertEqual(self.store.agent(agent["id"])["status"], "paused")
        resumed = self.store.update_agent(agent["id"], status="queued", increment=True)
        self.assertEqual((resumed["status"], resumed["attempt"]), ("queued", 1))

    def test_report_notification_and_inbox_receipt_commit_atomically(self):
        agent = self.store.create_agent("inspect source", session=self.session)
        self.store.update_agent(agent["id"], status="running")
        self.store.send(agent["id"], "check alternative", session=self.session,
                        sender=self.session, message_id="instruction-one")
        with self.store._db() as db:
            db.execute("CREATE TRIGGER reject_report BEFORE INSERT ON inbox WHEN NEW.kind='report' BEGIN SELECT RAISE(ABORT,'rejected report'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.complete_agent(agent["id"], "report", session=self.session,
                                      inbox_ids=["instruction-one"])
        self.assertEqual(self.store.agent(agent["id"])["status"], "running")
        self.assertEqual(len(self.store.inbox(agent["id"], unread_only=True)), 1)
        with self.store._db() as db:
            db.execute("DROP TRIGGER reject_report")
        saved = self.store.complete_agent(agent["id"], "report", session=self.session,
                                          inbox_ids=["instruction-one"])
        self.assertEqual((saved["status"], saved["report"]), ("completed", "report"))
        self.assertEqual(self.store.inbox(agent["id"], unread_only=True), [])
        self.assertEqual(self.store.inbox(self.session)[0]["body"], "report")

    def test_goal_requires_explicit_criterion_and_enforces_turn_limit(self):
        goals = GoalController(self.store)
        goal = goals.create("Inspect code", "All listed modules have regression tests",
                            session=self.session, turn_limit=2)
        with self.assertRaises(ValueError):
            goals.create("Another", "Another criterion", session=self.session)
        goals.tick(self.session)
        self.assertEqual(self.store.goal(goal["id"])["status"], "active")
        goals.tick(self.session)
        self.assertEqual(self.store.goal(goal["id"])["status"], "blocked")
        self.assertEqual(goals.begin_review(goal["id"], session=self.session)["status"], "reviewing")
        resumed = goals.set_status(goal["id"], "active", session=self.session)
        self.assertEqual((resumed["turns"], resumed["status"]), (0, "active"))

    def test_referee_requires_checks_and_persists_independent_verdict(self):
        verdict = {"complete": True, "evidence": "Both checks have evidence.",
                   "checks": [{"criterion": "tests", "passed": True, "evidence": "494 passed"}]}
        self.assertTrue(validate_verdict(verdict))
        inconsistent = {**verdict, "checks": [{"criterion": "tests", "passed": False, "evidence": "failure"}]}
        self.assertFalse(validate_verdict(inconsistent))
        with self.assertRaises(ValueError):
            validate_verdict({"complete": True, "evidence": "self declared", "checks": []})

        from types import SimpleNamespace
        (self.root / "evidence.txt").write_text("verified artifact")
        goal = GoalController(self.store).create("Inspect code", "Tests pass", session=self.session,
                                                 machine_checks=[{"type": "file_exists", "path": "evidence.txt"}])
        session = SimpleNamespace(runtime=self.store, session_id=self.session, workspace=self.root,
                                  mode="api", model="judge-model",
                                  api={"base_url": "http://localhost", "api_key": ""}, effort="high",
                                  history=[{"role": "assistant", "content": "Tests pass: 494"}],
                                  result={"status": "completed"}, cancel=threading.Event(), notices=[])
        session.notice = session.notices.append
        with patch("oggi.agents.runtime.goals.provider.completion", return_value=json.dumps(verdict)) as call:
            result = judge(session, goal["id"])
        self.assertEqual(result["status"], "complete")
        self.assertEqual(call.call_args.args[0], "api")
        self.assertIn("independent completion referee", call.call_args.args[1][0]["content"])
        self.assertTrue(self.store.goal_reviews(goal["id"])[0]["complete"])

    def test_model_cannot_complete_goal_when_local_evidence_fails(self):
        from types import SimpleNamespace
        goal = GoalController(self.store).create("Inspect code", "Artifact exists", session=self.session,
                                                 machine_checks=[{"type": "file_exists", "path": "missing.txt"}])
        session = SimpleNamespace(runtime=self.store, session_id=self.session, workspace=self.root,
                                  mode="api", model="judge-model", api={}, effort="default",
                                  history=[], result=None, cancel=threading.Event(), notices=[])
        session.notice = session.notices.append
        with patch("oggi.agents.runtime.goals.provider.completion") as call:
            result = judge(session, goal["id"])
        call.assert_not_called()
        self.assertEqual(result["status"], "active")
        verdict = json.loads(result["verdict"])
        self.assertFalse(verdict["complete"])
        self.assertFalse(verdict["machine_checks"][0]["passed"])

    def test_goal_without_machine_checks_cannot_be_model_completed(self):
        from types import SimpleNamespace
        goal = GoalController(self.store).create("Inspect code", "Self reported", session=self.session)
        session = SimpleNamespace(runtime=self.store, session_id=self.session, workspace=self.root,
                                  mode="api", model="judge-model", api={}, effort="default",
                                  history=[], result=None, cancel=threading.Event())
        with self.assertRaisesRegex(ValueError, "本地验收规则"):
            judge(session, goal["id"])
        self.assertEqual(self.store.goal(goal["id"])["status"], "active")


class TextObservationTests(unittest.TestCase):
    def test_turn_references_only_expand_explicit_text_reads(self):
        from oggi.agents.runtime.text import reference_paths
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            project, folder = base / "project", base / "外部 数据"
            project.mkdir()
            folder.mkdir()
            source, other = folder / "x.txt", folder / "y.txt"
            secret, outside = folder / ".env", base / "outside.txt"
            for path in (source, other, secret, outside):
                path.write_text("example")
            files = reference_paths([str(source)])
            folders = reference_paths([str(folder)])
            self.assertEqual(json.loads(read_text(project, str(source), references=files))["content"], "example")
            self.assertEqual(json.loads(read_text(project, str(other), references=folders))["content"], "example")
            for path, refs in ((source, ()), (other, files), (outside, folders), (secret, folders)):
                with self.assertRaises(ValueError):
                    read_text(project, str(path), references=refs)
            def deny(action, path):
                self.assertEqual((action, path), ("read", source.as_posix()))
                raise PermissionError()
            with self.assertRaises(PermissionError):
                read_text(project, str(source), references=folders, permission_check=deny)
            if os.name != "nt":
                link = folder / "redirect"
                link.symlink_to(outside)
                with self.assertRaises(ValueError):
                    read_text(project, str(link), references=folders)

    def test_read_text_chunks_unicode_and_blocks_binary_or_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "notes.txt").write_text("水稻🌾\n" + "abcdef" * 3000, encoding="utf-8")
            first = json.loads(read_text(root, "notes.txt", length=20))
            second = json.loads(read_text(root, "notes.txt", offset=first["next_offset"], length=20))
            self.assertEqual(first["offset"], 0)
            self.assertEqual(second["offset"], 20)
            self.assertTrue(first["truncated"])
            self.assertEqual((first["content"] + second["content"]), (root / "notes.txt").read_text()[:40])
            (root / "binary.dat").write_bytes(b"a\0b")
            (root / ".env").write_text("secret")
            (root / ".env.local").write_text("test")
            (root / "example.txt").write_text('{"api_key":"example-test-token"}')
            for name in ("binary.dat", ".env", ".env.local", "example.txt", "id_rsa", "missing.txt"):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    read_text(root, name)
            with self.assertRaises(ValueError):
                read_text(root, "notes.txt", offset=-1)
            (root / "safe.py").write_text('payload = {"api_key": api_key}\ntoken = data.get("token")\n')
            self.assertIn("api_key", json.loads(read_text(root, "safe.py"))["content"])
            (root / "hardcoded.py").write_text('api_key = "actual-secret-value"\n')
            with self.assertRaisesRegex(ValueError, "凭据"):
                read_text(root, "hardcoded.py")

    def test_large_observation_is_fully_spilled_and_readable_by_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            original = "header\n" + "x" * 20000 + "\nfooter"
            packet = json.loads(externalize(root, original))
            self.assertTrue(packet["externalized"])
            path = root / packet["output_path"]
            self.assertEqual(path.read_text(), original)
            self.assertEqual(packet["preview"], original[:8000])
            offset, content = packet["next_offset"], packet["preview"]
            while offset < len(original):
                chunk = json.loads(read_text(root, packet["output_path"], offset=offset, length=12000))
                content += chunk["content"]
                offset = chunk["next_offset"]
            self.assertEqual(offset, len(original))
            self.assertFalse(chunk["truncated"])
            self.assertEqual(content, original)
            self.assertEqual(externalize(root, "short"), "short")


if __name__ == "__main__":
    unittest.main()

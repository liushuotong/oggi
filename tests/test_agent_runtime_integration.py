import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.agents.desktop_workflow import investigations, resume_investigation
from oggi.agents.agents.planner import converse
from oggi.agents.runtime.permissions import PermissionPolicy
from oggi.agents.runtime.goals import GoalController
from oggi.agents.runtime.desktop import handle as runtime_handle


class RuntimeIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = temp
        self.root = Path(temp.name).resolve() / "workspace"
        self.root.mkdir()
        env = patch.dict(os.environ, {"XDG_STATE_HOME": temp.name, "XDG_CONFIG_HOME": temp.name,
                                      "HOME": temp.name}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        self.api = {"base_url": "http://localhost", "api_key": "", "model": "test"}

    def test_model_reads_text_and_continues_from_externalized_observation(self):
        (self.root / "notes.txt").write_text("水稻材料\n" + "abc" * 40, encoding="utf-8")
        calls = []
        def completion(mode, messages, model, cancel, *, api=None):
            calls.append(messages)
            if len(calls) == 1:
                return json.dumps({"action": "read_text", "path": "notes.txt", "offset": 0, "length": 20})
            packet = json.loads(messages[-1]["content"].split("Tool observation:\n", 1)[1])
            self.assertEqual(packet["content"], (self.root / "notes.txt").read_text()[:20])
            return json.dumps({"action": "reply", "text": "read complete"})
        with patch("oggi.agents.llm.provider.completion", side_effect=completion):
            answer, decision = converse("Read notes", [], [], self.root, "test", None,
                                        threading.Event(), self.api)
        self.assertEqual((answer, decision, len(calls)), ("read complete", None, 2))

        for index in range(90):
            (self.root / ("file-" + str(index).zfill(2) + "-" + "x" * 180 + ".txt")).touch()
        calls = []
        spilled = {}
        def large_completion(mode, messages, model, cancel, *, api=None):
            calls.append(messages)
            if len(calls) == 1:
                return json.dumps({"action": "list", "path": "."})
            packet = json.loads(messages[-1]["content"].split("Tool observation:\n", 1)[1])
            if len(calls) == 2:
                self.assertTrue(packet["externalized"])
                spilled.update(packet)
                return json.dumps({"action": "read_text", "path": packet["output_path"],
                                   "offset": packet["next_offset"], "length": 12000})
            self.assertIn("file-", packet["content"])
            return json.dumps({"action": "reply", "text": "large read complete"})
        with patch("oggi.agents.llm.provider.completion", side_effect=large_completion):
            answer, _ = converse("List many files", [], [], self.root, "test", None,
                                 threading.Event(), self.api)
        self.assertEqual(answer, "large read complete")
        path = self.root / spilled["output_path"]
        self.assertTrue(path.is_file())
        listed = json.loads(path.read_text())
        self.assertEqual(len(listed), 91)
        self.assertEqual(len([name for name in listed if name.startswith("file-")]), 90)
        self.assertIn("notes.txt", listed)

    def test_permission_denial_reaches_model_without_disclosing_file(self):
        secret_text = "private project result"
        (self.root / "notes.txt").write_text(secret_text)
        calls = []
        def deny(action, target, **kwargs):
            raise PermissionError("权限规则已拒绝读取")
        def completion(mode, messages, model, cancel, *, api=None):
            calls.append(messages)
            if len(calls) == 1:
                return json.dumps({"action": "read_text", "path": "notes.txt"})
            self.assertIn("权限规则已拒绝", messages[-1]["content"])
            self.assertNotIn(secret_text, messages[-1]["content"])
            return json.dumps({"action": "reply", "text": "permission denied"})
        with patch("oggi.agents.llm.provider.completion", side_effect=completion):
            answer, _ = converse("Read", [], [], self.root, "test", None, threading.Event(),
                                 {**self.api, "permission_check": deny})
        self.assertEqual(answer, "permission denied")

    def test_stale_runtime_command_cannot_write_into_current_session(self):
        session = Session(self.root, lambda *_: None, mode="api")
        request = {"action": "create_goal", "session": "0" * 32,
                   "objective": "stale", "criterion": "reject this"}
        with self.assertRaisesRegex(ValueError, "会话已切换"):
            runtime_handle(session, request)
        self.assertEqual(session.runtime.goals(session=session.session_id), [])

    def test_goal_turn_limit_stops_further_work(self):
        session = Session(self.root, lambda *_: None, mode="api")
        session.model = ""
        GoalController(session.runtime).create("limited", "stop after one turn", session=session.session_id,
                                               turn_limit=1)
        session.turn("first ordinary message")
        goal = session.runtime.goals(session=session.session_id)[0]
        self.assertEqual((goal["status"], goal["turns"]), ("blocked", 1))
        before = len(session.history)
        with self.assertRaisesRegex(ValueError, "轮数上限"):
            session.turn("second ordinary message")
        self.assertEqual(len(session.history), before)

    def test_project_goal_follows_chats_but_not_another_workspace(self):
        first = Session(self.root, lambda *_: None, mode="api")
        second = Session(self.root, lambda *_: None, mode="api")
        elsewhere = self.root / "other"
        elsewhere.mkdir()
        other = Session(elsewhere, lambda *_: None, mode="api")
        created = runtime_handle(first, {"action": "create_goal", "objective": "Check the project",
                                         "criterion": "Tests pass", "turn_limit": 1,
                                         "machine_checks": [{"type": "file_exists", "path": "test.txt"}]})
        goal_id = created["goals"][0]["id"]
        self.assertNotEqual(first.session_id, second.session_id)
        self.assertEqual(runtime_handle(second, {})["goals"][0]["id"], goal_id)
        self.assertEqual(runtime_handle(other, {})["goals"], [])
        with self.assertRaises(ValueError):
            runtime_handle(other, {"action": "goal_status", "id": goal_id, "status": "paused"})
        with self.assertRaises(ValueError):
            runtime_handle(second, {"action": "create_goal", "objective": "Another", "criterion": "Check"})
        second.api, second.model = self.api, "test"
        with patch("oggi.agents.llm.provider.completion", return_value='{"action":"reply","text":"Checking"}') as model:
            second.turn("What is next?")
        packet = json.loads(model.call_args.args[1][-1]["content"])
        self.assertEqual(packet["project_goal"]["objective"], "Check the project")
        self.assertEqual(first.runtime.goal(goal_id)["turns"], 1)
        with self.assertRaisesRegex(ValueError, "轮数上限"):
            first.turn("One more turn")
        runtime_handle(second, {"action": "goal_status", "id": goal_id, "status": "paused"})
        self.assertEqual(runtime_handle(first, {})["goals"][0]["status"], "paused")
        runtime_handle(first, {"action": "goal_status", "id": goal_id, "status": "active"})
        self.assertEqual(second.runtime.goal(goal_id)["turns"], 0)
        (self.root / "test.txt").write_text("passed")
        from oggi.agents.runtime.goals import judge
        verdict = {"complete": True, "evidence": "passed", "checks": [
            {"criterion": "Tests pass", "evidence": "passed", "passed": True}]}
        with patch("oggi.agents.llm.provider.completion", return_value=json.dumps(verdict)):
            judge(second, goal_id)
        self.assertTrue(runtime_handle(first, {})["goals"][0]["verdict"]["complete"])

    def test_project_last_run_is_checked_from_a_different_chat(self):
        from oggi.agents.runtime import verification
        first = Session(self.root, lambda *_: None, mode="api")
        second = Session(self.root, lambda *_: None, mode="api")
        manifest = self.root / "run.json"
        record = {"status": "completed", "steps": [{"status": "completed", "tool": "demo"}]}
        manifest.write_text(json.dumps(record))
        first.model = ""
        with patch("oggi.agents.agents.conversation.execute", return_value=(manifest, record)), patch.object(first, "show_results"):
            first.run_plan()
        goal = {"machine_checks": [{"type": "run_completed"}]}
        self.assertTrue(verification.evaluate(second, goal)[0]["passed"])
        manifest.write_text("[]")
        self.assertFalse(verification.evaluate(second, goal)[0]["passed"])

    def test_resume_without_model_preserves_task_and_attempt(self):
        session = Session(self.root, lambda *_: None, mode="api")
        session.model = ""
        agent = session.runtime.create_agent("inspect", session=session.session_id)
        before = session.runtime.update_agent(agent["id"], status="paused", error="retry later")
        with self.assertRaisesRegex(ValueError, "Configure a model"):
            resume_investigation(session, agent["id"])
        self.assertEqual(session.runtime.agent(agent["id"]), before)

    def test_mark_all_covers_multiple_pages_and_respects_recipient(self):
        session = Session(self.root, lambda *_: None, mode="api")
        sid, store = session.session_id, session.runtime
        for _ in range(105):
            store.send(sid, "sample", session=sid)
        store.send("other", "independent", session="other")
        self.assertEqual(store.sync(recipient=sid)["unread"], 105)
        self.assertEqual(runtime_handle(session, {"action":"ack", "ids":[]})["unread"], 105)
        self.assertEqual(runtime_handle(session, {"action":"ack"})["unread"], 0)
        self.assertEqual(store.unread_count("other"), 1)

    def test_runtime_cursor_is_per_conversation(self):
        store = Session(self.root, lambda *_: None, mode="api").runtime
        store.append("progress", {}, session="a")
        b = store.append("progress", {}, session="b")
        self.assertEqual(store.sync(recipient="b", limit=1)["events"], [b])
        self.assertEqual(store.sync(recipient="a", after=b["seq"])["events"], [])

    def test_collect_reports_accepts_opaque_and_keyword_only_callbacks(self):
        from oggi.agents.agents.subagents import collect_reports

        class Opaque:
            __signature__ = "unavailable"

            def __call__(self, task, usage):
                return task

        def two_args(task, usage, *, optional=None):
            return task

        for callback in (Opaque(), two_args):
            reports = collect_reports(["sample"], callback, lambda *_: None, threading.Event(), None)
            self.assertEqual(reports[0]["report"], "sample")

    def test_read_only_mode_blocks_execution_before_executor(self):
        session = Session(self.root, lambda *_: None, mode="api")
        (self.root / "input.fa").write_text(">a\nAAA\n")
        PermissionPolicy(session.runtime).set_mode("read_only")
        session.turn("/add mafft input.fa")
        with patch("oggi.agents.agents.conversation.execute") as execute, self.assertRaises(PermissionError):
            session.turn("/run")
        execute.assert_not_called()

    def test_desktop_subagent_uses_workspace_read_policy(self):
        session = Session(self.root, lambda *_: None, mode="api")
        session.api, session.model = self.api, "test"
        text = "private project result"
        (self.root / "notes.txt").write_text(text)
        (self.root / "alias.txt").symlink_to("notes.txt")
        outside = self.root.parent / "outside.txt"
        outside.write_text(text)
        session.permission_policy.set_mode("standard")
        session.permission_policy.add_rule("read", "notes.txt", "deny")

        def reply(message):
            def send(*args, **kwargs):
                self.assertIn(message, args[1][-1]["content"])
                self.assertNotIn(text, args[1][-1]["content"])
                return json.dumps({"action": "reply", "text": "Read blocked"})
            return send

        for path, error in (("alias.txt", "权限规则已拒绝"), (str(outside), "工作区内")):
            calls = iter((json.dumps({"action": "read_text", "path": path}), reply(error)))

            def completion(*args, **kwargs):
                response = next(calls)
                return response(*args, **kwargs) if callable(response) else response

            with self.subTest(path=path), patch("oggi.agents.llm.provider.completion", side_effect=completion):
                investigations(session, ["read a file"])
                self.assertEqual(session.runtime.inbox(session.session_id)[0]["body"], "Read blocked")

    def test_subagent_report_survives_resume_and_inbox_is_acknowledged(self):
        session = Session(self.root, lambda *_: None, mode="api")
        session.api = {"provider": "openai", "base_url": "http://localhost", "api_key": "", "model": "test"}
        session.model = "test"
        with patch("oggi.agents.llm.provider.completion", return_value=json.dumps({"action": "reply", "text": "first report"})):
            investigations(session, ["inspect one question"])
        agent = session.runtime.agents(session=session.session_id)[0]
        self.assertEqual((agent["status"], agent["report"]), ("completed", "first report"))
        self.assertEqual(session.runtime.inbox(session.session_id)[0]["body"], "first report")
        session.runtime.send(agent["id"], "check the alternative explanation", session=session.session_id,
                             sender=session.session_id, message_id="resume-instruction")
        requests = []
        def resumed(mode, messages, model, cancel, *, api=None):
            requests.append(messages)
            return json.dumps({"action": "reply", "text": "second report"})
        with patch("oggi.agents.llm.provider.completion", side_effect=resumed):
            resume_investigation(session, agent["id"])
        saved = session.runtime.agent(agent["id"])
        self.assertEqual((saved["status"], saved["report"], saved["attempt"]), ("completed", "second report", 1))
        payload = json.dumps(requests[0], ensure_ascii=False)
        self.assertIn("first report", payload)
        self.assertIn("check the alternative explanation", payload)
        self.assertEqual(session.runtime.inbox(agent["id"], unread_only=True), [])

    def test_settings_inbox_opens_and_marks_other_chat_without_switching(self):
        from oggi.agents.agents import checkpoint

        first = Session(self.root, lambda *_: None, mode="api")
        first.say("Saved question", "user")
        checkpoint.autosave(first)
        current = Session(self.root, lambda *_: None, mode="api")
        store = current.runtime
        for chat, body in ((first.session_id, "Old report"), (current.session_id, "Current report")):
            store.send(chat, body, session=chat, sender="worker", kind="report")
        base = {"session": current.session_id, "workspace": str(self.root)}
        listing = runtime_handle(current, dict(base, action="inbox_list"))
        self.assertEqual({row["id"]: row["unread"] for row in listing["chats"]},
                         {first.session_id: 1, current.session_id: 1})
        self.assertTrue(all(row["total"] == 1 and row["errors"] == 0 for row in listing["chats"]))
        opened = runtime_handle(current, dict(base, action="inbox_open", chat=first.session_id))
        self.assertEqual([row["body"] for row in opened["messages"]], ["Old report"])
        self.assertEqual(store.unread_count(first.session_id), 1)
        runtime_handle(current, dict(base, action="inbox_ack", chat=first.session_id))
        self.assertEqual(store.unread_count(first.session_id), 0)
        self.assertEqual(store.unread_count(current.session_id), 1)
        self.assertEqual(current.session_id, base["session"])
        with self.assertRaisesRegex(ValueError, "工作区"):
            runtime_handle(current, dict(base, action="inbox_open", chat="0" * 32))

    def test_bridge_controls_permissions_goal_and_disconnect_sync(self):
        process = subprocess.Popen([sys.executable, "-B", "-m", "oggi.agents.tui_bridge", "--startup-config",
                                    json.dumps({"workspace": str(self.root), "provider": "api", "desktop": True})],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                                   env=dict(os.environ, XDG_STATE_HOME=self.temp.name, XDG_CONFIG_HOME=self.temp.name))
        def request(kind, data, expected):
            print(json.dumps({"command_type": kind, "payload": data}), file=process.stdin, flush=True)
            for line in process.stdout:
                event = json.loads(line)
                if event["event_type"] == expected:
                    return event["payload"]
            self.fail("Bridge stopped before " + expected)
        try:
            initial = request("desktop_runtime", {"action": "get"}, "desktop_runtime")
            self.assertEqual(initial["permissions"]["mode"], "open")
            rule = request("desktop_runtime", {"action": "add_permission_rule", "action_kind": "execute",
                                                "target": "mafft", "effect": "deny"}, "desktop_runtime")
            self.assertEqual(rule["permissions"]["rules"][0]["target"], "mafft")
            goal = request("desktop_runtime", {"action": "create_goal", "objective": "inspect runtime",
                                                "criterion": "bridge test passes", "turn_limit": 3}, "desktop_runtime")
            self.assertEqual(goal["goals"][0]["status"], "active")
            synced = request("desktop_poll", {"after": 0}, "runtime_sync")
            self.assertEqual(synced["workspace"], str(self.root))
            self.assertGreaterEqual(synced["cursor"], 2)
            again = request("desktop_poll", {"after": synced["cursor"]}, "runtime_sync")
            self.assertEqual(again["events"], [])
            self.assertEqual(again["cursor"], synced["cursor"])
        finally:
            process.stdin.close()
            process.wait(timeout=10)
            process.stdout.close()


if __name__ == "__main__":
    unittest.main()

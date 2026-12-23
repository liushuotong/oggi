import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from oggi import cli
from oggi.agents.agents import checkpoint, link
from oggi.agents.agents.conversation import Session


class LinkTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, HOME=tmp.name, XDG_CONFIG_HOME=tmp.name, XDG_STATE_HOME=tmp.name,
                         OGGI_AGENT_SESSION="0", CODEX_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.desktop = Session(self.root, lambda *_: None, mode="api")
        self.terminal = Session(self.root, lambda *_: None, mode="api")

    def save(self, session, desktop):
        session.say("test", "user")
        checkpoint.autosave(session)
        link.publish(session, desktop)

    def test_desktop_to_tui_requires_explicit_request(self):
        self.save(self.desktop, True)
        self.assertNotIn("open", link.poll(self.terminal, False))
        link.request_desktop(self.terminal)
        target = link.poll(self.terminal, False)["open"]
        self.assertEqual(target, {"path":str(self.root), "id":self.desktop.session_id})
        self.assertNotIn("open", link.poll(self.terminal, False))
        self.terminal.workspace = self.root / "other"
        self.terminal.workspace.mkdir()
        link.request_desktop(self.terminal)
        self.assertNotIn("open", link.poll(self.terminal, False))

    def test_gui_only_opens_explicit_private_request_once(self):
        self.save(self.terminal, False)
        with patch.object(sys, "platform", "darwin"), patch.object(link.subprocess, "run") as launch:
            link.open_gui(self.root)
            launch.assert_called_once()
        self.assertNotIn("open", link.poll(self.terminal, False))
        target = link.poll(self.desktop, True)["open"]
        self.assertEqual(target["id"], self.terminal.session_id)
        self.assertNotIn("open", link.poll(self.desktop, True))
        if os.name != "nt":
            self.assertEqual(link._root().stat().st_mode & 0o077, 0)

    def test_cli_launches_separately_packaged_desktop(self):
        runtime = self.root / "runtime"
        desktop = self.root / ("oggi-desktop.exe" if os.name == "nt" else "oggi-desktop")
        with patch.object(sys, "platform", "win32" if os.name == "nt" else "linux"), \
                patch.object(sys, "prefix", str(runtime)), patch.object(link.subprocess, "Popen") as launch:
            with self.assertRaisesRegex(ValueError, "Install the oggi desktop package"):
                link.open_gui(self.root)
            self.assertFalse((link._root() / "open.json").exists())
            desktop.touch()
            link.open_gui(self.root)
            self.assertEqual(launch.call_args.args[0], [str(desktop), "--workspace", str(self.root)])

    def test_expired_untrusted_and_archived(self):
        self.save(self.terminal, False)
        with patch.object(sys, "platform", "darwin"), patch.object(link.subprocess, "run"):
            with patch.object(link.time, "time", return_value=1):
                link.open_gui(self.root)
            self.assertNotIn("open", link.poll(self.desktop, True))
            link.open_gui(self.root)
            checkpoint._path(self.root, self.terminal.session_id).unlink()
            self.assertNotIn("open", link.poll(self.desktop, True))
        link._write(link._root() / "open.json", dict(path=str(self.root), id="saved", created=link.time.time()))
        self.assertNotIn("open", link.poll(self.desktop, True))

    def test_changed_checkpoint_forks(self):
        self.save(self.desktop, True)
        first = self.desktop.session_id
        checkpoint.switch(self.terminal, self.root, first)
        link.publish(self.terminal, False)
        link.before_turn(self.desktop)
        self.save(self.desktop, True)
        link.publish(self.terminal, False)
        link.before_turn(self.terminal)
        self.assertNotEqual(first, self.terminal.session_id)
        self.assertIsNone(self.terminal.review_id)
        self.assertEqual(len(checkpoint.read(self.root, first)["history"]), 2)

    def test_concurrent_checkpoint_forks(self):
        self.save(self.desktop, True)
        first = self.desktop.session_id
        checkpoint.switch(self.terminal, self.root, first)
        link.publish(self.terminal, False)
        link.before_turn(self.desktop)
        try:
            link.before_turn(self.terminal)
            self.assertNotEqual(self.terminal.session_id, first)
        finally:
            link.publish(self.desktop, True)
            link.publish(self.terminal, False)

    def test_cli_does_not_send_arguments_or_output(self):
        with patch.object(sys, "argv", ["oggi", "identify", "--secret", "private-sentinel-001"]), \
                patch.object(Path, "cwd", return_value=self.root), \
                patch.object(cli, "_dispatch", side_effect=SystemExit(1)):
            with self.assertRaises(SystemExit):
                cli.main()
        events = link.poll(self.desktop, True)["events"]
        self.assertEqual([e["status"] for e in events], ["started", "failed"])
        self.assertEqual(set(events[0]), {"tool","workspace","status","time"})
        self.assertNotIn("private-sentinel-001", str(events))
        self.assertFalse(link.poll(self.desktop, True)["events"])
        with patch.dict(os.environ, OGGI_AGENT_SESSION="1"), link.observe("identify"):
            pass
        self.assertFalse(link.poll(self.desktop, True)["events"])

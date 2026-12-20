import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class DesktopPanels(unittest.TestCase):
    def test_queries_do_not_create_conversations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = str(Path(tmp).resolve())
            process = subprocess.Popen(
                [sys.executable, "-B", "-m", "oggi.agents.tui_bridge", "--startup-config",
                 json.dumps({"workspace": root, "provider": "api"})],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8",
                env=dict(os.environ, XDG_STATE_HOME=tmp, XDG_CONFIG_HOME=tmp))
            queries = [
                ("desktop_info", {"section": key, "request": key, "name": name})
                for key, name in [("account",""), ("usage",""), ("mcp",""), ("skills",""),
                                  ("skills","family-tree"), ("tools","identify")]
            ]
            queries += [("desktop_settings", {"command": action}) for action in ("/model", "/effort", "/unknown")]
            # Wait for each read-only panel result before shutting down the worker.
            try:
                for kind, data in queries + [("list_chats", {"path":root})]:
                    print(json.dumps(dict(command_type=kind, payload=data)), file=process.stdin, flush=True)
                    end = {"desktop_settings":"settings_finished", "desktop_info":"desktop_info",
                           "list_chats":"chats_open"}[kind]
                    for line in process.stdout:
                        event = json.loads(line)
                        self.assertNotIn(event["event_type"], ("turn_started","transcript_delta","error"))
                        if event["event_type"] == end:
                            break
                    else:
                        self.fail("Bridge stopped before panel response")
                    payload = event["payload"]
                    if kind == "desktop_info":
                        self.assertNotIn("error", payload)
                        self.assertEqual(payload["request"], data["request"])
                    if kind == "list_chats":
                        self.assertEqual(payload["chats"], [])
            finally:
                process.stdin.close()
                process.stdout.close()
                process.wait(timeout=5)

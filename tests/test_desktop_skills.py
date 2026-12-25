import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.plugins import skill_actions, skills


class SkillManagement(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,dict(HOME=tmp.name,USERPROFILE=tmp.name,XDG_CONFIG_HOME=tmp.name,
                       XDG_STATE_HOME=tmp.name,CODEX_HOME=tmp.name),clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.path=self.root/"skills"/"local-checks"/"SKILL.md"
        self.path.parent.mkdir(parents=True)
        self.text="---\nname: local-checks\ndescription: Demo\n---\nCheck assumptions first."
        self.path.write_text(self.text,encoding="utf-8")
        self.events=[]
        self.s=Session(self.root,lambda k,p:self.events.append((k,p)),mode="api")
        self.s.api=dict(provider="openai",base_url="http://localhost/v1",api_key="",model="demo")
        self.s.model="demo"

    def test_install_and_remove_without_touching_source(self):
        self.assertEqual(skills.manage(dict(action="codex"))["candidates"],["local-checks"])
        self.assertEqual(skills.manage(dict(action="import",value="local-checks"))["installed"],"local-checks")
        self.assertEqual(skills.install(self.path.parent),"local-checks")
        self.assertEqual(skills.describe("local-checks"),self.text)
        self.assertTrue(skills.catalog()["local-checks"].is_relative_to(skills.user_root()))
        self.path.write_text(self.text+" changed")
        with self.assertRaises(ValueError):
            skills.install(self.path)
        with self.assertRaises(ValueError):
            skills.remove("family-tree")
        skills.remove("local-checks")
        self.assertNotIn("local-checks",skills.catalog())
        self.assertTrue(self.path.is_file())

    def test_invalid_or_sensitive_instructions(self):
        for text in ("",self.text.replace("local-checks","../../escape"),self.text+"\npassword=private-example"):
            self.path.write_text(text)
            with self.assertRaises(ValueError):
                skills.install(self.path)
        self.assertNotIn("local-checks",skills.catalog())

    def test_reference_injected_only_for_selected_request(self):
        skills.install(self.path)
        for marker in ("@local-checks","/skill local-checks","$local-checks","使用 local-checks"):
            self.assertEqual(skills.invocation(marker+" task"),("local-checks","task"))
        with patch("oggi.agents.llm.provider.completion",return_value="outline") as model:
            self.s.turn("@local-checks design a table")
            sent=json.loads(model.call_args.args[1][-1]["content"])
            self.assertEqual(sent["selected_skill"]["instructions"],self.text)
            self.assertNotIn("approve",model.call_args.kwargs["api"]["actions"])
            self.s.turn("another request")
            self.assertNotIn("selected_skill",json.loads(model.call_args.args[1][-1]["content"]))
        self.assertNotIn("Check assumptions first",str(self.s.history))

    def test_profile_local_exact_shortcuts(self):
        skills.install(self.path)
        cfg=skills.user_root().parent/"skill-actions"/"local-checks.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps(dict(targets={"demo":dict(type="ssh",host="private.example",
                                                        actions=["状态","负载"])})))
        self.assertNotIn("private.example",skills.describe("local-checks"))
        self.assertNotIn(self.text,skills.describe("local-checks"))
        with patch.object(skill_actions,"_check",return_value="local output") as run, \
                patch("oggi.agents.llm.provider.completion",side_effect=AssertionError("network")):
            self.s.turn("@local-checks")
            run.assert_not_called()
            self.s.turn("@local-checks 查看 demo 的负载")
            run.assert_called_once()
            argv=run.call_args.args[0]
            self.assertEqual(argv[-1],"uptime")
            self.assertIn("StrictHostKeyChecking=yes",argv)
            self.assertNotIn("local output",str(self.s.history))
            self.assertFalse(skill_actions.local(self.s,"local-checks","demo 负载;其他指令"))
            self.assertFalse(skill_actions.local(self.s,"local-checks","不要查看 demo 负载"))
            run.assert_called_once()

    def test_mcp_import_never_starts_process_or_overwrites(self):
        file=self.root/"config.json"
        file.write_text(json.dumps({"mcpServers":{"demo":{"command":"never-start"}}}))
        with patch("subprocess.Popen",side_effect=AssertionError("launched")):
            self.assertEqual(skills.manage(dict(action="mcp",value=str(file)))["servers"],["demo"])
            with self.assertRaises(ValueError):
                skills.manage(dict(action="mcp",value=str(file)))
            file.write_text(json.dumps({"mcpServers":{"other":{"command":"demo","env":{"key":"secret"}}}}))
            with self.assertRaises(ValueError):
                skills.manage(dict(action="mcp",value=str(file)))

    def test_mcp_list_toggle_and_remove_preserve_disabled_rows(self):
        from oggi.plugins import mcp_config
        target=self.root/"mcp.json"
        target.write_text(json.dumps({"mcpServers":{
            "on":{"command":"server-on","args":["--flag"]},
            "off":{"url":"https://example.org/mcp?secret=hidden","enabled":False},
        }}))
        with patch.dict(os.environ,{"OGGI_MCP_CONFIG":str(target)}):
            initial=skills.manage(dict(action="mcp_list"))["mcp"]
            self.assertTrue(initial["editable"])
            rows={row["name"]:row for row in initial["servers"]}
            self.assertTrue(rows["on"]["enabled"])
            self.assertFalse(rows["off"]["enabled"])
            self.assertEqual(rows["off"]["detail"],"https://example.org")
            self.assertNotIn("secret",json.dumps(initial))
            enabled=skills.manage(dict(action="mcp_enable",value="off"))["mcp"]
            self.assertTrue(all(row["enabled"] for row in enabled["servers"]))
            self.assertIn("off",mcp_config.servers())
            disabled=skills.manage(dict(action="mcp_disable",value="on"))["mcp"]
            self.assertNotIn("on",mcp_config.servers())
            self.assertFalse({row["name"]:row for row in disabled["servers"]}["on"]["enabled"])
            removed=skills.manage(dict(action="mcp_remove",value="off"))["mcp"]
            self.assertEqual([row["name"] for row in removed["servers"]],["on"])
            with self.assertRaises(ValueError):
                skills.manage(dict(action="mcp_remove",value="missing"))

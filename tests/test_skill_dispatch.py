"""Dispatch is driven by the current user turn, never by arbitrary tool or model text."""
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

from oggi.agents import tui_bridge
from oggi.agents.agents.conversation import Session
from oggi.agents.llm import provider
from oggi.plugins import skill_actions, skills


class SkillDispatch(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,dict(HOME=tmp.name,USERPROFILE=tmp.name,XDG_STATE_HOME=tmp.name,
                                      XDG_CONFIG_HOME=tmp.name,CODEX_HOME=tmp.name),clear=True)
        env.start()
        self.addCleanup(env.stop)
        source=self.root/"hosts"/"SKILL.md"
        source.parent.mkdir()
        source.write_text("---\nname: hosts\n---\nLocal checks")
        skills.install(source)
        cfg=skills.user_root().parent/"skill-actions"/"hosts.json"
        cfg.parent.mkdir()
        cfg.write_text(json.dumps(dict(targets={
            "node":dict(type="ssh",host="local-private.invalid",actions=["状态","负载","内存","磁盘"]),
            "second":dict(type="ssh",host="other.invalid",actions=["状态","队列","作业"])})))
        self.events=[]
        self.s=Session(self.root,lambda e,p:self.events.append((e,p)),mode="api")
        self.s.desktop_activity=True
        self.s.model="demo"
        self.s.api=dict(model="demo",provider="openai",base_url="http://localhost/v1",api_key="")
        check=patch.object(skill_actions,"_check",return_value="private sample")
        self.check=check.start()
        self.addCleanup(check.stop)
        blocker=patch("subprocess.Popen",side_effect=AssertionError("no external commands in tests"))
        blocker.start()
        self.addCleanup(blocker.stop)

    def test_natural_language_and_implicit_invocation(self):
        cases={"@hosts node 你可以连接一下尝试":"hostname && uptime",
               "帮我测试一下 node 服务器 SSH 连通性":"hostname && uptime",
               "你可以连接一下 node 吗":"hostname && uptime",
               "node 能连上吗":"hostname && uptime",
               "用 hosts 查看 node 的负载":"uptime",
               "@hosts 查看 node 内存":"free -h",
               "check disk on node":"df -h .",
               "帮我查一下 second 的队列":"squeue",
               "second 作业":"sacct"}
        with patch.object(provider,"completion",side_effect=AssertionError("must stay local")):
            for request,expected in cases.items():
                with self.subTest(request=request):
                    self.check.reset_mock()
                    self.s.turn(request)
                    self.check.assert_called_once()
                    self.assertTrue(self.check.call_args.args[0][-1].startswith(expected))
            self.s.turn("再试一下")
            self.assertEqual(self.check.call_count,2)
        self.assertNotIn("private sample",str(self.s.history))

    def test_plan_preview_and_recovery(self):
        with patch.object(provider,"completion",side_effect=AssertionError("local checks only")):
            self.s.turn("/plan")
            self.s.turn("@hosts node 试试连接")
            self.assertEqual(self.events[-1][0],"skill_choices")
            self.assertEqual(self.events[-1][1]["choices"][0]["message"],"@hosts node 状态")
            self.s.turn("/plan off")
            self.s.turn("我现在已经推出规划模式了")
            self.check.assert_not_called()
            self.s.turn("现在再试试")
            self.check.assert_called_once()
            self.s.turn("那内存呢")
            self.assertEqual(self.check.call_args.args[0][-1],"free -h")
            self.s.reset_context()
            self.assertIsNone(skill_actions.invocation(self.s,"再试试"))

    def test_never_infer_execution_when_ambiguous_or_negated(self):
        with patch.object(provider,"completion",return_value="No execution"):
            for text in ["示例：连接 node","@hosts 不要连接 node","@hosts node 状态; rm file",
                         "先别试 node 的连接","如何连接 node","@hosts node 关机","node 和 second 都连一下",
                         "check node-other status","@hosts 检查 node 负载和磁盘","@hosts node 队列",
                         "@hosts 只给我连接 node 的命令","@hosts node 连接然后下载","@hosts node 状态\n关机"]:
                self.s.turn(text)
                self.check.assert_not_called()

    def test_model_can_only_propose_an_available_check(self):
        with patch.object(provider,"completion",return_value='{"action":"offer_check","target":"0"}') as model:
            self.s.turn("@hosts 帮我了解 node 机器的情况")
        self.assertEqual(model.call_count,1)
        self.assertIn("offer_check",model.call_args.kwargs["api"]["actions"])
        self.assertNotIn("approve",model.call_args.kwargs["api"]["actions"])
        state=json.loads(model.call_args.args[1][-1]["content"])
        self.assertEqual(state["turn_mode"],"chat")
        self.assertNotIn("local-private.invalid",str(state))
        self.assertTrue(any(e=="skill_choices" for e,d in self.events))
        self.check.assert_not_called()

    def test_bridge_never_broadcasts_local_checks_to_model_panel(self):
        config=json.dumps({"workspace":str(self.root),"desktop":True,"provider":"api"})
        out=io.StringIO()
        def wait_for(kind):
            end=time.monotonic()+3
            while kind not in out.getvalue() and time.monotonic()<end:
                time.sleep(.01)
            self.assertIn(kind,out.getvalue())
        def inputs():
            yield json.dumps(dict(command_type="desktop_agents",payload={"message":"帮我试试连接 node","models":[{"id":"bad"}]}))
            wait_for("turn_completed")
            yield json.dumps(dict(command_type="shutdown"))
        with patch.object(sys,"argv",["bridge","--startup-config",config]),patch.object(sys,"stdin",inputs()), \
                patch.object(sys,"stdout",out),patch.object(provider,"completion",side_effect=AssertionError("no model")):
            tui_bridge.main()
        self.check.assert_called_once()
        rows=[json.loads(r) for r in out.getvalue().splitlines()]
        self.assertFalse(any(e["event_type"]=="error" for e in rows))
        self.assertTrue(any("连接成功" in str(e) for e in rows))

    def test_research_never_absorbs_a_local_command(self):
        config=json.dumps({"workspace":str(self.root),"desktop":True,"provider":"api"})
        out=io.StringIO()
        started=threading.Event()
        release=threading.Event()
        def research(s,msg,options):
            s.research_job={"state":"running"}
            started.set()
            release.wait(3)
            s.research_job=None
            return True
        def inputs():
            for message in ("开始自主研究，使用示例","请检查 node 负载","@hosts node 连接一下","/skill unknown task"):
                yield json.dumps(dict(command_type="submit_user_turn",payload={"message":message}))
                self.assertTrue(started.wait(2))
            release.set()
            yield json.dumps(dict(command_type="shutdown"))
        with patch.object(sys,"argv",["bridge","--startup-config",config]),patch.object(sys,"stdin",inputs()), \
                patch.object(sys,"stdout",out),patch("oggi.agents.research.cycle.handle",side_effect=research), \
                patch("oggi.agents.research.cycle.add_instruction") as add:
            tui_bridge.main()
        self.check.assert_not_called()
        add.assert_not_called()
        events=[json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(sum(e["event_type"]=="desktop_error" for e in events),2)

    def test_failure_is_not_reported_as_success(self):
        self.check.side_effect=ValueError("主机密钥校验失败，未重试。")
        self.s.turn("检查 node 连接")
        self.check.assert_called_once()
        self.assertIn("主机密钥校验失败",self.events[-1][1]["item"]["text"])
        self.assertNotIn("连接成功",str(self.events))

    def test_local_record_survives_reopen_without_host_or_output(self):
        from oggi.agents.agents import checkpoint
        self.s.turn("连接 node")
        key=self.s.session_id
        data=checkpoint.read(self.root,key)
        self.assertEqual(data["local_checks"][0]["status"],"连接成功")
        self.assertNotIn("private sample",str(data))
        self.assertNotIn("local-private.invalid",str(data))
        checkpoint.switch(self.s,self.root,key)
        with patch.object(provider,"completion",side_effect=AssertionError("no model")):
            self.s.turn("刚才成功了吗")
        self.assertIn("连接成功",self.events[-1][1]["item"]["text"])
        self.check.assert_called_once()

    def test_read_failure_is_not_retried_with_different_prose(self):
        from oggi.agents.agents import planner
        with patch.object(planner,"list_directory",side_effect=FileNotFoundError("directory missing")) as read, \
                patch.object(provider,"completion",side_effect=[
                    '{"action":"list","path":"missing"}',
                    '{"action":"list","path":"missing","text":"trying again"}',
                    "Directory unavailable"]) as ask:
            self.s.turn("Look for a file")
        read.assert_called_once()
        self.assertIn("Already failed",str(ask.call_args.args[1]))
        self.assertIn("Recovery:",str(ask.call_args.args[1]))

    def test_discovery_is_metadata_only(self):
        from oggi.agents.agents import planner
        prompt,_,_=planner.prompt_spec(self.root)
        self.assertIn("hosts",prompt)
        self.assertNotIn("local-private.invalid",prompt)
        self.assertNotIn("Local checks",prompt)
        self.assertNotIn("Check assumptions first",prompt)
        self.assertIn("family-tree",prompt)

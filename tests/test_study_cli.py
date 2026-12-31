"""Shared desktop, command-line and TUI project research contracts."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import oggi
from oggi.agents.agents import checkpoint
from oggi.agents.entrypoints import study
from oggi.agents.research import cycle, pipeline
from oggi.agents.tools import categories, registry


class SharedResearch(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        here = Path.cwd()
        self.addCleanup(os.chdir, here)
        os.chdir(self.root)
        cfg = self.root / "config" / "oggi"
        cfg.mkdir(parents=True)
        (cfg / "api.json").write_text(json.dumps({"provider":"openai","base_url":"http://127.0.0.1:1",
                                                "model":"offline","api_key":""}))
        (cfg / "api-active.json").write_text('"openai"')
        env = patch.dict(os.environ, {"HOME":str(self.root), "XDG_STATE_HOME":str(self.root/"state"),
            "XDG_CONFIG_HOME":str(cfg.parent), "OGGI_AGENT_PROVIDER":"api",
            "PYTHONPATH":str(Path(oggi.__file__).resolve().parents[1])})
        env.start()
        self.addCleanup(env.stop)
        (self.root/"test.csv").write_text("id,value\na,10\nb,20\n")

    def invoke(self,*args):
        return study.run(study.parser().parse_args(args))

    def cli(self,*args):
        out = subprocess.check_output([sys.executable,"-B","-m","oggi",*args], text=True, timeout=30)
        return json.loads(out)

    def test_projects_share_drafts_and_revision_checks(self):
        plan = self.cli("research","cycle","plan","Use test.csv offline","--file","test.csv",
                        "--tokens","1000","--rounds","2","--minutes","unlimited")
        key = plan["draft_id"]
        self.assertEqual([plan["budget"],plan["limit"],plan["minutes"]],[1000,2,None])
        self.assertEqual(checkpoint.read(self.root,plan["session"])["history"], [])
        self.assertEqual(pipeline.list_drafts(self.root)[0]["session"],plan["session"])
        self.assertEqual(self.invoke("show",key)["revision"],plan["revision"])
        cfg = {"steps":{"brief.editorial":{"enabled":False}}}
        updated = pipeline.update_draft_overrides(self.root,key,cfg)
        with self.assertRaises(ValueError):
            self.invoke("approve",key,"--revision",plan["revision"])
        with patch.object(cycle.Cycle,"run",return_value=("paused","paused")) as run:
            job = self.invoke("approve",key,"--revision",updated["approval_token"])
            self.assertEqual(run.call_count,1)
            self.assertEqual(job["state"],"paused")
        self.assertEqual(self.invoke("limits",key,"--tokens","2000")["budget"],2000)
        self.assertEqual(self.invoke("status",key)["budget"],2000)
        with patch.object(cycle.Cycle,"run",return_value=("completed","finished")):
            self.assertEqual(self.invoke("resume",key)["state"],"completed")
        with self.assertRaises(ValueError):
            self.invoke("approve",key,"--revision",updated["approval_token"])

    def test_catalog_and_workspace_commands(self):
        tools = self.cli("tools","--json")
        self.assertEqual(tools, categories.catalog())
        names = [t["name"] for g in tools for t in g["tools"] if t["kind"]=="command"]
        self.assertCountEqual(names,registry.names())
        self.assertEqual(self.invoke("sources","test.csv")["materials"][0]["label"],"test.csv")
        self.assertEqual(self.invoke("list")["cycles"],[])
        cfg = self.root/"overrides.json"
        cfg.write_text('{"steps":{"brief.editorial":{"enabled":false}}}')
        self.invoke("configure",str(cfg))
        self.assertFalse(self.invoke("pipeline")["config"]["steps"]["brief.editorial"]["enabled"])

    def test_explicit_id_survives_history_limit_and_never_resumes_another_job(self):
        plan = self.invoke("plan", "Compare test.csv offline", "--file", "test.csv")
        session = plan["session"]
        folder = cycle._folder(self.root)
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(42):
            job_id = f"{i:032x}"
            job = dict(id=job_id, workspace=str(self.root), session=session, state="paused",
                       started_at=i+1, updated=i+1, files=[], events=[], round=1, limit=2)
            (folder/(job_id+".json")).write_text(json.dumps(job))
        original = "0"*32
        self.assertEqual(len(self.invoke("list")["cycles"]),40)
        self.assertEqual(len(self.invoke("list","--all")["cycles"]),42)
        self.assertEqual(self.invoke("status",original)["id"],original)
        self.invoke("limits",original,"--rounds","3")
        self.assertEqual(cycle.latest(self.root,session)["id"],job_id)
        with patch.object(cycle.Cycle, "run") as run, self.assertRaises(ValueError):
            self.invoke("resume",original)
        run.assert_not_called()
        self.assertEqual(self.invoke("status",job_id)["limit"],2)

    def test_invalid_options_do_not_grant_history_or_start_calls(self):
        opts = self.root/"options.json"
        for bad in ({"history":"false"}, {"parallel":1}, {"reviewers":["wrong"]},
                    {"author":{"id":"current","extra":"invalid"}}, {"files":"test.csv"}):
            opts.write_text(json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.invoke("plan","Compare groups","--options",str(opts))
        self.assertFalse(self.invoke("list")["drafts"])

    def test_concurrent_save_during_load_does_not_replace_or_fork_the_chat(self):
        plan = self.invoke("plan","Compare groups")
        key = plan["session"]
        original = checkpoint.switch
        def load_and_change(session, root, session_id):
            original(session, root, session_id)
            path = checkpoint._path(root,session_id)
            record = checkpoint.read(root,session_id)
            record["history"] = [{"role":"user","content":"New message"}]
            record["messages"] = 1
            checkpoint._write(path, record)
        with patch.object(checkpoint,"switch",side_effect=load_and_change), self.assertRaises(ValueError):
            self.invoke("plan","Another question","--session",key)
        self.assertEqual(checkpoint.read(self.root,key)["history"][0]["content"],"New message")
        self.assertEqual(len(self.invoke("list")["drafts"]),1)

    def test_terminal_research_plan_is_recoverable_from_cli(self):
        bridge = subprocess.Popen([sys.executable,"-B","-m","oggi.agents.tui_bridge",
            "--startup-config",json.dumps({"workspace":str(self.root),"provider":"api"})],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            bridge.stdin.write(json.dumps({"command_type":"submit_user_turn",
                "payload":{"message":"/research --plan Offline run"}})+"\n")
            bridge.stdin.flush()
            for line in bridge.stdout:
                event=json.loads(line)
                if event["event_type"]=="error":
                    self.fail(event["payload"]["message"])
                if event["event_type"]=="turn_completed":
                    break
        finally:
            bridge.communicate('{"command_type":"shutdown"}\n',timeout=15)
        self.assertEqual(bridge.returncode,0)
        draft, = self.invoke("list")["drafts"]
        self.assertEqual(self.invoke("show",draft["draft_id"])["goal"],"Offline run")
        self.assertTrue(checkpoint.read(self.root,draft["session"])["history"])

import json
import os
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from oggi.agents.research import desktop as d


class DesktopResearch(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.session = SimpleNamespace(session_id="one", workspace=self.root, cancel=threading.Event(),
            emit=Mock(), say=Mock(), mode="api", model="lead", models={"codex":""}, effort="default",
            api=dict(provider="openai", base_url="http://localhost/v1", api_key=""),
            history=[], steps=[], snapshot=Mock(), show_plan=Mock())
        (self.root/"data.txt").write_text("Example: two plus two is four.")
        self.request = dict(session="one", workspace=str(self.root), files=["data.txt"],
            language="en", action="draft", question="Check this illustration",
            reviewers=[{"id":"antigravity","model":"model-1"},{"id":"antigravity","model":"model-2"}])
        for context in (patch.object(d.checkpoint,"autosave"), patch.object(d.antigravity,"executable",return_value="agy"),
                        patch.dict(os.environ,{"XDG_CONFIG_HOME":str(self.root/"settings")})):
            context.start()
            self.addCleanup(context.stop)

    def generate(self, **kw):
        d.handle(self.session, {**self.request, **kw}, "Write")

    def test_parallel_reviews_and_revision(self):
        barrier=threading.Barrier(2, timeout=4)
        def reviewer(messages, model, cancel, session_id):
            packet=json.loads(messages[-1]["content"])
            self.assertEqual(packet["draft"],"first [S1]")
            self.assertNotIn("reviews",packet)
            self.assertEqual(packet["sources"][0]["filename"],"data.txt")
            barrier.wait()
            return model
        with patch.object(d.antigravity,"completion",side_effect=reviewer), \
             patch.object(d.provider,"completion",side_effect=["first [S1]", "revision [S1]"]) as lead:
            self.generate(parallel=True)
            self.assertEqual(lead.call_count,2)
            revised=json.loads(lead.call_args.args[1][-1]["content"])
            self.assertEqual(revised["reviews"],["model-1","model-2"])
        self.assertEqual(len(d.library(self.root)["documents"]),4)
        result=self.session.say.call_args.args[0]
        self.assertIn("revision [S1]",result)
        self.assertIn("data.txt",result)
        self.assertIn("03-revised.md",result)

    def test_failure_keeps_draft_and_successful_review(self):
        with patch.object(d.provider,"completion",return_value="first [S1]") as lead, \
             patch.object(d.antigravity,"completion",side_effect=[RuntimeError("private error"),"ok"]) as review:
            with self.assertRaisesRegex(ValueError,"Review incomplete") as failure:
                self.generate(parallel=False)
            self.assertNotIn("private error",str(failure.exception))
            self.assertEqual([c.args[1] for c in review.call_args_list],["model-1","model-2"])
            lead.assert_called_once()
        files=d.library(self.root)["documents"]
        self.assertEqual(len(files),2)
        self.assertTrue(any(n.endswith("02-review-2.md") for n in files))

    def test_cancellation_and_project_boundaries(self):
        (self.root/"private.txt").write_text("password=never-send-this")
        (self.root/"escape.txt").symlink_to(Path(__file__).resolve())
        with patch.object(d.provider,"completion") as send:
            for values in [{"files":[]},{"workspace":"other"},{"session":"two"},{"files":["private.txt"]},
                           {"files":["escape.txt"]},{"reviewers":[dict(id="current")]}]:
                with self.assertRaises(ValueError):
                    self.generate(**values)
            self.session.cancel.set()
            with self.assertRaises(InterruptedError):
                self.generate()
            send.assert_not_called()
            self.assertFalse((self.root/"manuscripts").exists() and list((self.root/"manuscripts").iterdir()))

    def test_managed_profile_unchanged(self):
        profile=dict(provider="openai", base_url="http://localhost/v1", api_key="", model="original")
        with patch.object(d.desktop_profiles,"_catalog",return_value={"profile":profile}), \
             patch.object(d.provider,"completion",return_value="# Proposal") as call:
            self.generate(author=dict(id="profile",model="other"),action="outline",reviewers=[],files=[])
            self.assertEqual(call.call_args.args[2],"other")
            self.assertEqual(self.session.model,"lead")
            self.assertEqual(profile["model"],"original")

    def test_cli_message_is_on_stdin_and_no_shell(self):
        with patch.object(d.antigravity,"_run",return_value=dict(response="answer")) as call, \
             patch.object(d.antigravity.usage_log,"attempt"):
            self.generate(author=dict(id="antigravity",model="test"),reviewers=[])
            args,payload,_=call.call_args.args
            self.assertNotIn("two plus two",str(args))
            self.assertIn("two plus two",json.loads(payload)["message"]["content"])
            self.assertIn("--sandbox",args)
            self.assertNotIn("--dangerously-skip-permissions",args)

    def test_plan_needs_approval(self):
        (self.root/"toy.csv").write_text("x,y\n1,2\n")
        self.generate(action="start", data="toy.csv")
        self.session.show_plan.assert_called_once()
        self.assertEqual(self.session.steps[0]["tool"],"research")
        self.assertEqual(self.session.steps[0]["args"][:3],["start","--data","toy.csv"])
        with self.assertRaises(ValueError):
            self.generate(action="start",data="toy.csv")

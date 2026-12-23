import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.research import cycle
from oggi.agents.llm import usage_log


PROPOSAL=json.dumps(dict(hypothesis="Group difference?",falsifier="equal",analysis=dict(
    kind="group",x="value",y="group",source="S1")))
ACCEPT=json.dumps(dict(decision="accept",issues="addressed",next="none"))
REVISE=json.dumps(dict(decision="revise",issues="count missing",next="check n"))


class ResearchCycleTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,dict(XDG_STATE_HOME=tmp.name,XDG_CONFIG_HOME=tmp.name,HOME=tmp.name),clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.events=[]
        # These tests isolate the measurement and revision loop. Screening runs separately.
        for m in (patch.object(cycle.questions,"audit",side_effect=lambda c,b:c.job.setdefault("approved_question",{"question":"Group difference?"})),
                  patch.object(cycle.publication,"design",return_value=[])):
            m.start()
            self.addCleanup(m.stop)
        self.s=Session(self.root,lambda k,p:self.events.append((k,p)),mode="api")
        self.s.api=dict(model="main",api_key="not-sent",provider="openai",base_url="http://localhost/v1")
        self.s.model="main"
        (self.root/"demo.csv").write_text("group,value\nA,1\nA,3\nB,4\nB,8\nB,NA\n")

    def run_job(self,question="开始自主研究，使用 demo.csv，最多两轮",**options):
        self.assertTrue(cycle.handle(self.s,question,options))
        return cycle.history(self.root)[0]

    def test_review_loop_with_measurement(self):
        with patch.object(cycle.desktop,"_ask",side_effect=[PROPOSAL,"draft1",REVISE,PROPOSAL,"draft2",ACCEPT]) as ask:
            job=self.run_job()
        self.assertEqual((job["round"],job["limit"],job["state"],job["calls"]),(2,2,"completed",6))
        self.assertEqual(ask.call_args_list[3].args[-1]["feedback"],[REVISE])
        self.assertNotIn("group,value",str(ask.call_args_list[0].args[-1]["sources"]))
        self.assertNotIn("not-sent",json.dumps(job))
        files=list((self.root/"manuscripts").iterdir())
        self.assertEqual(len([f for f in files if f.suffix==".tex"]),2)
        self.assertTrue(any("-Fig1.png" in f.name for f in files))
        measurements=json.loads(next(p for p in files if p.suffix==".json").read_text())
        self.assertEqual(measurements["groups"]["B"]["mean"],6)
        self.assertEqual(measurements["omitted"],1)
        self.assertIn("draft2",self.s.history[-1]["content"])
        self.assertNotIn('"decision"',self.s.history[-1]["content"])
        self.assertTrue(any(k=="research_progress" and p["state"]=="running" for k,p in self.events))

    def test_pause_resume_same_stage_and_cancel(self):
        def pause(*_):
            self.s.cancel.set()
            raise InterruptedError
        def interrupt_review(session,route,prompt,packet):
            if "Review independently" in prompt:
                return pause()
            return PROPOSAL if "falsifiable hypothesis" in prompt else "draft"
        with patch.object(cycle.desktop,"_ask",side_effect=interrupt_review):
            job=self.run_job()
        self.assertEqual(job["state"],"paused")
        self.s.cancel.clear()
        with patch.object(cycle.desktop,"_ask",return_value=ACCEPT) as call:
            result=self.run_job("继续研究")
            call.assert_called_once()
        self.assertEqual(result["state"],"completed")
        self.assertEqual(result["id"],job["id"])
        with patch.object(cycle.desktop,"_ask",side_effect=pause):
            self.run_job()
        self.s.cancel.clear()
        self.assertEqual(self.run_job("取消研究")["state"],"cancelled")

    def test_limits_and_stop(self):
        def ask(*_):
            with usage_log.attempt("provider","m",dict(session_id=self.s.session_id),self.s.cancel):
                usage_log.tokens(10,2)
            return PROPOSAL
        with patch.object(cycle.desktop,"_ask",side_effect=ask):
            j=self.run_job("自主研究，最多 12 tokens")
            self.assertEqual((j["state"],j["calls"],j["tokens"]),("limit",1,12))
        with patch.object(cycle.desktop,"_ask",side_effect=["idea","draft",REVISE]):
            self.assertEqual(self.run_job("自主研究，最多1轮")["state"],"limit")
        with patch.object(cycle.desktop,"_ask",side_effect=["idea","draft",'{"decision":"stop"}']):
            self.assertEqual(self.run_job()["state"],"blocked")

    def test_parallel_independent_review_and_single_writer(self):
        barrier=threading.Barrier(2,timeout=4)
        def ask(session,route,prompt,packet):
            if "Review independently" in prompt:
                barrier.wait()
                return ACCEPT
            if "full working manuscript" in prompt:
                self.assertEqual(route[2],"main")
                return "draft"
            return PROPOSAL
        with patch.object(cycle.antigravity,"executable",return_value="agy"),patch.object(cycle.desktop,"_ask",side_effect=ask):
            job=self.run_job(reviewers=[dict(id="antigravity",model=m) for m in ("m1","m2")])
        self.assertEqual(job["calls"],6)
        self.assertEqual(job["state"],"completed")
        self.assertEqual(sum(f.endswith(".json") for f in job["files"]),1)

    def test_intent_and_safety(self):
        for text in ["暂不启动自主研究","怎么启动自主研究？","普通对话","这篇论文应该投到什么期刊？"]:
            self.assertIsNone(cycle.intent(text))
        for text in ["自主研究，目标期刊是某刊","开始自主研究，为什么会出现分组差异？","我要发某期刊，参考论文做分析","/research topic"]:
            self.assertEqual(cycle.intent(text),"start")
        for name in [".hidden.md","key.txt"]:
            (self.root/name).write_text("password=secret-value")
            with self.assertRaises(ValueError):
                self.run_job(files=[name])
        self.assertFalse(cycle.history(self.root))

    def test_reference_query_is_scoped(self):
        with patch.object(cycle.literature,"search",return_value=[]) as search:
            cycle._references("不要发送正文。目标期刊：Example Journal，检索词：public terms。")
            search.assert_called_once_with("public terms Example Journal",limit=4)

    def test_conversational_research_start(self):
        history=[{"role":"user","content":"先设计自主研究的方案，我说开始再开始"}]
        self.assertIsNone(cycle.intent(history[0]["content"]))
        self.assertIsNone(cycle.intent("开始吧"))
        self.assertEqual(cycle.intent("开始吧，一轮一轮的弄到可以发表",history),"start")
        self.assertEqual(cycle.intent("现在你开始自动的研究就行\n这些东西你都自己解决"),"start")
        self.assertIsNone(cycle.intent("能开始自动的研究吗？",history))
        self.assertIsNone(cycle.intent("先不要做自动研究",history))
        self.assertEqual(cycle.limits("一轮一轮的弄到可发表")["limit"],3)

    def test_explicit_team_primary_code_and_retry(self):
        from collections import Counter
        calls=Counter()
        def ask(session,route,prompt,packet):
            calls[route[2]]+=1
            if 'falsifiable hypothesis' in prompt:return PROPOSAL
            if 'lead reviewer' in prompt:
                self.assertEqual(route[2],"review")
                return "code checks"
            if 'Review independently' in prompt:
                if route[2]=="review" and calls["review"]==2:
                    raise cycle.desktop.TemporaryModelError("HTTP 502")
                return ACCEPT
            self.assertEqual(packet["code_review_unexecuted"],"code checks")
            return "draft"
        with patch.object(cycle.antigravity,"executable",return_value="agy"),patch.object(cycle.desktop,"_ask",side_effect=ask),patch.object(self.s.cancel,"wait",return_value=False):
            job=self.run_job("开始自动研究，代码复核，高推理",reviewers=[dict(id="antigravity",model=m) for m in ("review","other")])
        self.assertEqual(job["state"],"completed")
        self.assertEqual(calls,{"main":2,"review":3,"other":1})
        self.assertTrue(job["models"][0].endswith(" · 高"))
        self.assertTrue(any("code-review" in n for n in job["files"]))

    def test_unavailable_secondary_never_votes_or_replaces_primary(self):
        def ask(session,route,prompt,packet):
            if "Review independently" in prompt:
                if route[2]=="secondary" and packet['round']==1:
                    raise ValueError("No response")
                return ACCEPT
            return PROPOSAL if "falsifiable hypothesis" in prompt else "draft"
        with patch.object(cycle.antigravity,"executable",return_value="agy"),patch.object(cycle.desktop,"_ask",side_effect=ask):
            job=self.run_job(reviewers=[dict(id="antigravity",model=m) for m in ("primary","secondary")])
        self.assertEqual((job["round"],job["state"]),(2,"completed"))
        self.assertTrue(any("复审未返回" in ev["detail"] for ev in job["events"]))

    def test_named_profile_wins_over_shorter_account_label(self):
        profiles={"a":dict(label="Studio",model="first"),"b":dict(label="Studio API",model="second",models=["third"])}
        with patch.object(cycle.desktop_profiles,"_catalog",return_value=profiles):
            result=cycle._team(self.s,"Studio API third 主审，高推理",{})
        self.assertEqual(result["reviewers"],[dict(id="b",model="third")])
        self.assertEqual(result["effort"],"high")

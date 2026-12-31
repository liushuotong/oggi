import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents.agents.conversation import Session
from oggi.agents.research import cycle, pipeline
from oggi.plugins import skills


PROPOSAL = json.dumps(dict(hypothesis="Group difference?", falsifier="equal",
                          analysis=dict(kind="group", x="value", y="group", source="S1")))
ACCEPT = json.dumps(dict(decision="accept", issues="", next="none"))


class SkillPackageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, dict(HOME=tmp.name, USERPROFILE=tmp.name, XDG_CONFIG_HOME=tmp.name,
                                          XDG_STATE_HOME=tmp.name, CODEX_HOME=str(self.root / "codex")), clear=True)
        env.start()
        self.addCleanup(env.stop)

    def make_source(self, name="multi-skill"):
        src = self.root / "sources" / name
        (src / "references").mkdir(parents=True)
        (src / "scripts").mkdir()
        (src / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Demo skill\n---\nBody rule.\n" + "详" * 12000,
                                     encoding="utf-8")
        (src / "references" / "guide.md").write_text("REFERENCE_BODY_UNIQUE", encoding="utf-8")
        (src / "scripts" / "run.py").write_text("print('never auto run')\n", encoding="utf-8")
        return src

    def test_full_package_install_idempotent_and_remove(self):
        src = self.make_source()
        self.assertEqual(skills.install(src), "multi-skill")
        dest = skills.user_root() / "multi-skill"
        self.assertEqual((dest / "references" / "guide.md").read_text(), "REFERENCE_BODY_UNIQUE")
        self.assertEqual((dest / "scripts" / "run.py").read_text(), "print('never auto run')\n")
        self.assertTrue(skills.local_text("multi-skill").endswith("详" * 100 + "\n") or "详" * 12000 in skills.local_text("multi-skill"))
        self.assertEqual(skills.install(src), "multi-skill")
        (src / "references" / "guide.md").write_text("changed in source")
        with self.assertRaises(ValueError):
            skills.install(src)
        (dest / "extra.txt").write_text("user added note")
        skills.remove("multi-skill")
        self.assertNotIn("multi-skill", skills.catalog())
        self.assertTrue((src / "scripts" / "run.py").is_file())
        removed = list(skills.user_root().glob(".removed-*"))
        self.assertEqual(len(removed), 1)
        self.assertTrue((removed[0] / "references" / "guide.md").is_file())
        self.assertTrue((removed[0] / "extra.txt").is_file())

    def test_symlink_and_credentials_rejected_in_package(self):
        src = self.make_source("unsafe-skill")
        secret = self.root / "outside-secret.txt"
        secret.write_text("private outside")
        (src / "references" / "leak.md").symlink_to(secret)
        with self.assertRaisesRegex(ValueError, "符号链接"):
            skills.install(src)
        (src / "references" / "leak.md").unlink()
        (src / "references" / "note.md").write_text("api_key = 'abcdef123456'")
        with self.assertRaisesRegex(ValueError, "凭据"):
            skills.install(src)
        self.assertFalse((skills.user_root() / "unsafe-skill").exists())

    def test_find_codex_project_and_path_skills(self):
        src = self.make_source("codex-demo")
        codex_dir = skills.codex_root() / "codex-demo"
        import shutil
        shutil.copytree(src, codex_dir)
        self.assertEqual(skills.find("codex-demo").parent.name, "codex-demo")
        ws = self.root / "project"
        proj = ws / ".agents" / "skills" / "proj-skill"
        proj.mkdir(parents=True)
        (proj / "SKILL.md").write_text("---\nname: proj-skill\ndescription: P\n---\nProject body", encoding="utf-8")
        self.assertEqual(skills.find("proj-skill", ws).read_text().endswith("Project body"), True)
        self.assertEqual(skills.find("proj-skill", ws), proj / "SKILL.md")
        with self.assertRaises(ValueError):
            skills.find("../escape", ws)


class PipelineRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, dict(HOME=tmp.name, USERPROFILE=tmp.name, XDG_CONFIG_HOME=tmp.name,
                                          XDG_STATE_HOME=tmp.name), clear=True)
        env.start()
        self.addCleanup(env.stop)
        for m in (patch.object(cycle.questions, "audit",
                              side_effect=lambda c, b: c.job.setdefault("approved_question", {"question": "Group difference?"})),
                  patch.object(cycle.publication, "design", return_value=[])):
            m.start()
            self.addCleanup(m.stop)
        self.events = []
        self.s = Session(self.root, lambda k, p: self.events.append((k, p)), mode="api")
        self.s.api = dict(model="main", api_key="not-sent", provider="openai", base_url="http://localhost/v1")
        self.s.model = "main"
        (self.root / "demo.csv").write_text("group,value\nA,1\nA,3\nB,4\nB,8\nB,NA\n", encoding="utf-8")
        self.installed = {}

    def add_skill(self, name, rule, refs=None):
        src = self.root / ("src-" + name)
        src.mkdir()
        (src / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {name} desc\n---\n{rule}\n", encoding="utf-8")
        for rel, body in (refs or {}).items():
            p = src / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        skills.install(src)
        self.installed[name] = skills.catalog()[name]
        return name

    def run_job(self, question="开始自主研究，使用 demo.csv，最多两轮", **options):
        self.assertTrue(cycle.handle(self.s, question, options))
        return cycle.history(self.root)[0]

    def test_defaults_empty_and_validation_guards(self):
        ov = pipeline.load_overrides(self.root)
        for spec in pipeline.STEPS:
            self.assertEqual(pipeline.effective_step(spec.id, ov)["skills"], [])
        self.assertEqual(ov, {"version": 1, "steps": {}})
        good = self.add_skill("good-skill", "Follow evidence.")
        pipeline.save_overrides(self.root, {"version": 1, "steps": {
            "manuscript.draft": {"skills": [good], "required_fields": ["x"]}}})
        loaded = pipeline.load_overrides(self.root)
        self.assertEqual(loaded["steps"]["manuscript.draft"]["skills"], [good])
        bad_cases = [
            {"version": 1, "steps": {"missing.step": {}}},
            {"version": 1, "steps": {"manuscript.draft": {"unknown_key": 1}}},
            {"version": 1, "steps": {"review.independent": {"enabled": False}}},
            {"version": 1, "steps": {"manuscript.draft": {"must_include": ["A"], "must_avoid": ["a"]}}},
            {"version": 1, "steps": {"manuscript.draft": {"max_retries": True}}},
            {"version": 1, "steps": {"manuscript.draft": {"max_retries": 4}}},
            {"version": 1, "steps": {"manuscript.draft": {"instruction": "api_key=abcdef123456"}}},
            {"version": 1, "steps": {"manuscript.draft": {"skills": ["does-not-exist-skill"]}}},
        ]
        for bad in bad_cases:
            with self.assertRaises(ValueError, msg=str(bad)):
                pipeline.validate_overrides(bad, self.root, check_skills=True)
        off = pipeline.validate_overrides({"steps": {"manuscript.argument": {"enabled": False}}}, self.root)
        self.assertFalse(pipeline.step_enabled(off, "manuscript.argument"))

    def test_skills_scoped_per_substep_and_not_saved_in_job_json(self):
        self.add_skill("alpha-scope", "ALPHA_ONLY_RULE_MARKER")
        self.add_skill("beta-write", "BETA_ONLY_RULE_MARKER")
        ov = {"version": 1, "steps": {
            "plan.propose": {"skills": ["alpha-scope"]},
            "manuscript.draft": {"skills": ["beta-write"]},
        }}
        prompts = []

        def ask(session, route, prompt, packet):
            prompts.append(prompt)
            if "Address the approved_question" in prompt:
                return PROPOSAL
            if "full working manuscript" in prompt:
                return "Draft body"
            if "Review independently" in prompt:
                return ACCEPT
            raise AssertionError("unexpected call")

        with patch.object(cycle.desktop, "_ask", side_effect=ask):
            job = self.run_job(overrides=ov)
        self.assertEqual(job["state"], "completed", job["stage"])
        alpha_prompts = [p for p in prompts if "ALPHA_ONLY_RULE_MARKER" in p]
        beta_prompts = [p for p in prompts if "BETA_ONLY_RULE_MARKER" in p]
        self.assertEqual(len(alpha_prompts), 1)
        self.assertIn("Address the approved_question", alpha_prompts[0])
        self.assertEqual(len(beta_prompts), 1)
        self.assertIn("full working manuscript", beta_prompts[0])
        self.assertEqual(job["step_states"]["plan.propose"]["skills"], ["alpha-scope"])
        self.assertEqual(job["step_states"]["manuscript.draft"]["skills"], ["beta-write"])
        raw_job = (cycle._folder(self.root) / (job["id"] + ".json")).read_text(encoding="utf-8")
        self.assertNotIn("ALPHA_ONLY_RULE_MARKER", raw_job)
        self.assertIn("alpha-scope", raw_job)

    def test_progressive_reference_loading_and_boundaries(self):
        self.add_skill("ref-skill", "Use references when needed.", {"references/detail.md": "REF_DETAIL_SECRET_77"})
        self.add_skill("other-skill", "Other body.", {"references/other.md": "OTHER_SECRET_88"})
        outside = self.root / "outside.txt"
        outside.write_text("OUTSIDE_SECRET_99")
        b = pipeline.load_bundle("ref-skill", self.root)
        docs, problems, _ = pipeline.fulfill_resources(
            [b], [{"skill": "other-skill", "path": "references/other.md"}], set(), 0)
        self.assertEqual(docs, [])
        self.assertTrue(problems)
        docs, problems, _ = pipeline.fulfill_resources(
            [b], [{"skill": "ref-skill", "path": "../outside.txt"}], set(), 0)
        self.assertEqual(docs, [])
        self.assertTrue(problems)
        self.assertNotIn("OUTSIDE_SECRET_99", str(problems) + str(docs))

        seen_packets = []

        def ask(session, route, prompt, packet):
            seen_packets.append(packet)
            if "Address the approved_question" in prompt:
                if "_skill_reference_files" not in packet:
                    return '{"skill_resources":[{"skill":"ref-skill","path":"references/detail.md"}]}'
                return PROPOSAL
            if "full working manuscript" in prompt:
                return "Draft body"
            return ACCEPT

        ov = {"steps": {"plan.propose": {"skills": ["ref-skill"]}}}
        with patch.object(cycle.desktop, "_ask", side_effect=ask):
            job = self.run_job(overrides=ov)
        self.assertEqual(job["state"], "completed", job["stage"])
        self.assertEqual(job["calls"], 4)
        propose_packets = [p for p in seen_packets if "request" in p and "round" in p and "analyses" not in p]
        self.assertNotIn("REF_DETAIL_SECRET_77", json.dumps(seen_packets[0]))
        self.assertIn("REF_DETAIL_SECRET_77", json.dumps(seen_packets[1]))
        self.assertEqual(job["step_states"]["plan.propose"]["resources_loaded"], 1)

    def test_local_validation_retry_never_caches_rejected_answer_and_pauses_on_exhaustion(self):
        attempts = []

        def flaky(session, route, prompt, packet):
            if "Address the approved_question" in prompt:
                attempts.append(packet.get("_rejected_previous_answer"))
                if len(attempts) == 1:
                    return '{"hypothesis":"incomplete"}'
                return PROPOSAL
            if "full working manuscript" in prompt:
                return "Draft body"
            return ACCEPT

        ov = {"steps": {"plan.propose": {"required_fields": ["hypothesis", "falsifier"],
                                        "must_include": ["Group"], "max_retries": 1}}}
        with patch.object(cycle.desktop, "_ask", side_effect=flaky):
            job = self.run_job(overrides=ov)
        self.assertEqual(job["state"], "completed", job["stage"])
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], None)
        self.assertEqual(attempts[1], '{"hypothesis":"incomplete"}')
        self.assertEqual(job["calls"], 4)
        self.assertEqual(job["step_states"]["plan.propose"]["calls"], 2)

        # Exhaustion pauses a fresh study and leaves no rejected answer in cache.
        from oggi.agents.agents.conversation import Session as S2
        s2 = S2(self.root, lambda k, p: None, mode="api")
        s2.session_id = "session-exhaust"
        s2.api = dict(self.s.api)
        s2.model = self.s.model
        with patch.object(cycle.desktop, "_ask", side_effect=lambda *a: "not json"):
            cycle.handle(s2, "开始自主研究，使用 demo.csv", {"overrides": {"steps": {
                "manuscript.draft": {"required_fields": ["title"], "max_retries": 1}}}})
        latest = max(cycle.history(self.root), key=lambda j: j["updated"])
        self.assertEqual(latest["state"], "paused")
        self.assertIn("校验未通过", latest["stage"])
        self.assertTrue(any("本地校验未通过" in ev.get("detail", "") for ev in latest["events"]))
        raw = json.loads((cycle._folder(self.root) / (latest["id"] + ".json")).read_text())
        self.assertNotIn("0", raw["cache"].get("撰写与修订", {}))
        self.assertEqual(raw["step_states"]["manuscript.draft"]["status"], "paused")

    def test_local_step_skill_review_only_when_configured(self):
        self.add_skill("coord-check", "Check local provenance carefully.")
        seen = []

        def ask(session, route, prompt, packet):
            seen.append(prompt)
            if "Audit the completed LOCAL coordinator outcome" in prompt:
                return '{"pass":true,"issues":"","notes":"ok"}'
            if "Address the approved_question" in prompt:
                return PROPOSAL
            if "full working manuscript" in prompt:
                return "Draft"
            return ACCEPT

        with patch.object(cycle.desktop, "_ask", side_effect=ask):
            job = self.run_job(overrides={"steps": {"analysis.local": {"skills": ["coord-check"]}}})
        self.assertEqual(job["state"], "completed")
        audit_prompts = [p for p in seen if "Audit the completed LOCAL coordinator outcome" in p]
        self.assertEqual(len(audit_prompts), 1)
        self.assertIn("Check local provenance carefully.", audit_prompts[0])

    def test_desktop_workflow_runs_directly_only_in_full_access(self):
        from oggi.agents.agents.desktop_workflow import templates
        from oggi.agents.analysis_dag.plan import step
        self.s.desktop_activity = True
        (self.root / "example.fa").write_text(">a\nAAACGT\n", encoding="utf-8")
        self.s.steps = [step("fasta-stats", ["--input", "example.fa", "-o", "counts.tsv"])]
        board=templates(dict(action="from_plan",session=self.s.session_id,workspace=str(self.root)),self.s)["board"]
        workflow=templates(dict(action="save",name="Sequence stats",**board))["saved_id"]
        self.s.steps=[]
        def run():
            cycle.handle(self.s,"/research Example", {"workflow_id":workflow})
        with patch.object(cycle.desktop,"_ask",side_effect=[PROPOSAL,"Draft",ACCEPT]) as study:
            self.s.plan_mode=True
            run()
            self.s.plan_mode=False
            self.s.permission_policy.set_mode("standard")
            run()
            self.s.permission_policy.set_mode("open")
            self.s.permission_policy.set_options({"auto_execute":False})
            run()
            self.assertFalse((self.root/"counts.tsv").exists())
            study.assert_not_called()
            self.assertEqual([k for k,v in self.events].count("research_plan_draft"),3)
            self.s.permission_policy.set_options({"auto_execute":True})
            run()
            self.assertEqual(study.call_count,3)
            self.assertEqual([k for k,v in self.events].count("research_plan_draft"),3)
            self.assertTrue((self.root/"counts.tsv").is_file())
            self.assertEqual(cycle.history(self.root)[0]["state"],"completed")

    def test_plan_becomes_editable_workflow_and_runs_only_after_research_approval(self):
        from oggi.agents.agents.desktop_workflow import templates
        from oggi.agents.analysis_dag.plan import step

        (self.root / "input reads.fa").write_text(">a\nAAA\n", encoding="utf-8")
        self.s.steps = [step("fasta-stats", ["--input", "input reads.fa", "-o", "lengths.tsv"])]
        board = templates(dict(action="from_plan", session=self.s.session_id,
                               workspace=str(self.root)), self.s)["board"]
        board["nodes"][0]["title"] = "Edited sequence stats"
        saved = templates(dict(action="save", name="Sequence stats", **board))["saved_id"]
        draft = cycle.create_draft(self.s, dict(message="离线自主研究", workflow_id=saved))["active_draft"]
        self.assertIn("input reads.fa", draft["workflow"]["commands"][0])
        self.assertFalse((self.root / "lengths.tsv").exists())
        self.assertEqual(pipeline.load_draft(self.root, draft["draft_id"])["workflow"]["steps"][0]["args"][1], "input reads.fa")

        def approve_question(runner,context):
            self.assertFalse((self.root / "lengths.tsv").exists())
            self.assertEqual(context["planned_workflow"]["tools"],["fasta-stats"])
            return runner.job.setdefault("approved_question",{"question":"Lengths?"})

        with patch.object(cycle.questions,"audit",side_effect=approve_question), \
             patch.object(cycle.desktop,"_ask",side_effect=[PROPOSAL,"Draft",ACCEPT]) as ask:
            cycle.approve_draft(self.s, dict(draft_id=draft["draft_id"], token=draft["approval_token"]))
        self.assertEqual(cycle.history(self.root)[0]["state"], "completed")
        self.assertTrue((self.root / "lengths.tsv").is_file())
        first=ask.call_args_list[0].args[-1]
        self.assertEqual(first["workflow_run"]["status"], "completed")
        self.assertIn("lengths.tsv", [s["name"] for s in first["sources"]])

    def test_question_rejection_prevents_attached_workflow(self):
        from oggi.agents.agents.desktop_workflow import templates
        from oggi.agents.analysis_dag.plan import step
        (self.root/"example.fa").write_text(">a\nAAA\n")
        self.s.steps=[step("fasta-stats",["--input","example.fa","-o","counts.tsv"])]
        board=templates(dict(action="from_plan",session=self.s.session_id,workspace=str(self.root)),self.s)["board"]
        workflow=templates(dict(action="save",name="Stats",**board))["saved_id"]
        draft=cycle.create_draft(self.s,dict(message="离线自主研究",workflow_id=workflow))["active_draft"]
        with patch.object(cycle.questions,"audit",return_value=None), \
             patch("oggi.agents.execution.executor.execute") as execute:
            cycle.approve_draft(self.s,dict(draft_id=draft["draft_id"],token=draft["approval_token"]))
            execute.assert_not_called()
        self.assertFalse((self.root/"counts.tsv").exists())
        self.assertEqual(cycle.history(self.root)[0]["state"],"blocked")

    def test_question_gate_skill_also_checks_an_accepted_candidate(self):
        config={"steps":{"question.gate":{"instruction":"Check controls."}}}
        with patch.object(cycle.desktop,"_ask",return_value='{"pass":false}') as ask, \
             patch.object(cycle.Cycle,"experiment") as measure:
            job=self.run_job("离线自主研究 demo.csv",overrides=config)
            ask.assert_called_once()
            self.assertTrue(ask.call_args.args[-1]["local_summary"]["approved"])
            measure.assert_not_called()
        self.assertEqual(job["state"],"paused")
        self.assertEqual(job["step_states"]["question.gate"]["status"],"paused")

    def test_new_chat_with_draft_survives_restart(self):
        from oggi.agents.agents import checkpoint
        draft=cycle.create_draft(self.s,{"message":"离线自主研究 demo.csv"})["active_draft"]
        other=Session(self.root,lambda *_:None,mode="api")
        other.api=dict(self.s.api)
        other.model=self.s.model
        request=dict(draft_id=draft["draft_id"],token=draft["approval_token"])
        self.assertEqual(pipeline.list_drafts(self.root)[0]["session"],self.s.session_id)
        with self.assertRaisesRegex(ValueError,"原对话"):
            cycle.approve_draft(other,request)
        self.assertIn(self.s.session_id,[x["id"] for x in checkpoint.choices(self.root)["chats"]])
        checkpoint.switch(other,self.root,self.s.session_id)
        with patch.object(cycle.desktop,"_ask",side_effect=[PROPOSAL,"Draft",ACCEPT]):
            cycle.approve_draft(other,request)
        self.assertEqual(cycle.history(self.root)[0]["state"],"completed")

    def test_disabled_editorial_has_no_side_effects(self):
        (self.root/"sample.png").write_bytes(b"image")
        with patch.object(cycle.publication,"prepare") as prepare, \
             patch.object(cycle.desktop,"_ask",side_effect=[PROPOSAL,"Draft",ACCEPT]) as ask:
            job=self.run_job("离线自主研究 demo.csv",files=["sample.png"],
                             overrides={"steps":{"brief.editorial":{"enabled":False}}})
        prepare.assert_not_called()
        self.assertEqual(job["state"],"completed")
        self.assertEqual(job["step_states"]["brief.editorial"]["status"],"skipped")
        self.assertEqual(ask.call_args_list[0].args[-1]["editorial"],{})

    def test_discovery_does_not_collect_project_material_or_conversation(self):
        self.s.say("private discussion","user")
        with patch.object(cycle.visual,"identify") as identify, \
             patch.object(cycle.desktop,"_material_path") as material:
            job, _ = cycle._prepare_start(self.s, "/discover urban trees", {
                "files":["unread.csv","unread.pdf"],"history":True,"workflow_id":"not-a-workflow"})
        identify.assert_not_called()
        material.assert_not_called()
        for key in ("history","sources","visual_files","visual_references"):
            self.assertEqual(job[key],[])
        self.assertNotIn("workflow",job)
        self.assertNotIn("private discussion",str(job))

    def test_limits_and_history_never_retarget_a_conversation(self):
        folder=cycle._folder(self.root)
        folder.mkdir(parents=True,exist_ok=True)
        sid=self.s.session_id
        for i in range(43):
            job=dict(id=f"{i:032x}",session=sid if i<2 else "other",workspace=str(self.root),
                     state="paused",round=1,limit=2,created=100-i,started_at=200+i,
                     events=[],files=[],minutes=2,budget=None)
            (folder/(job["id"]+".json")).write_text(json.dumps(job))
        old,current,other=[f"{i:032x}" for i in range(3)]
        self.assertEqual(len(cycle.history(self.root)),40)
        self.assertEqual(len(cycle.history(self.root,limit=None)),43)
        self.assertEqual(cycle.study(self.root,old)["session"],sid)
        cycle.set_job_limits(self.s,dict(job_id=old,minutes=15))
        self.assertEqual(cycle.study(self.root,old)["minutes"],15)
        self.assertEqual(cycle.latest(self.root,sid)["id"],current)
        for wrong in (old,other):
            with self.assertRaises(ValueError):
                cycle.handle(self.s,"/research cancel",{"job_id":wrong})
            self.assertEqual(cycle.study(self.root,wrong)["state"],"paused")
        cycle.handle(self.s,"/research cancel",{"job_id":current})
        self.assertEqual(cycle.study(self.root,current)["state"],"cancelled")

    def test_draft_revision_is_specific_and_concurrent_writes_are_refused(self):
        first, second = [cycle.create_draft(self.s, {"message":"离线自主研究"})["active_draft"] for _ in range(2)]
        self.assertNotEqual(first["approval_token"],second["approval_token"])
        key=second["draft_id"]
        with self.assertRaises(ValueError):
            cycle.approve_draft(self.s,dict(draft_id=key,token=first["approval_token"]))
        with pipeline.draft_lock(self.root,key):
            with self.assertRaises(cycle.changes.Conflict):
                pipeline.discard_draft(self.root,key)
            with self.assertRaises(cycle.changes.Conflict):
                pipeline.update_draft_overrides(self.root,key,{"steps":{}})
            with self.assertRaises(cycle.changes.Conflict):
                cycle.approve_draft(self.s,dict(draft_id=key,token=second["approval_token"]))
        with cycle._claim(self.root,self.s.session_id,conversation=True):
            with self.assertRaises(cycle.changes.Conflict):
                cycle.approve_draft(self.s,dict(draft_id=key,token=second["approval_token"]))
        self.assertEqual(pipeline.load_draft(self.root,key)["state"],"draft")

    def test_local_reviews_must_pass_after_resume_without_repeating_work(self):
        # A failed check never becomes a successful checkpoint merely by resuming.
        for sid in ("analysis.local","manuscript.typeset"):
            with self.subTest(step=sid):
                self.s=Session(self.root,lambda *_:None,mode="api")
                self.s.api=dict(model="main",api_key="",provider="openai",base_url="http://localhost/v1")
                self.s.model="main"
                verdicts=iter(['{"pass":false}',"not json",'{}','{"pass":"true"}','{"pass":true}'])
                def ask(session,route,prompt,packet):
                    if "Audit the completed LOCAL" in prompt:
                        return next(verdicts)
                    if "Address the approved_question" in prompt:
                        return PROPOSAL
                    if "full working manuscript" in prompt:
                        return "Draft"
                    return ACCEPT
                options={"steps":{sid:{"instruction":"Audit the output.","max_retries":0}}}
                with patch.object(cycle.desktop,"_ask",side_effect=ask), \
                     patch.object(cycle.charts,"analyse",wraps=cycle.charts.analyse) as measure, \
                     patch.object(cycle.publication,"export",return_value=True) as export:
                    job=self.run_job("离线自主研究 demo.csv，不要绘图",overrides=options)
                    for attempt in range(4):
                        self.assertEqual(job["state"],"paused")
                        self.assertEqual(job["step_states"][sid]["status"],"paused")
                        record=json.loads((cycle._folder(self.root)/(job["id"]+".json")).read_text())
                        self.assertNotIn("0",record["cache"].get("步骤复核·"+sid,{}))
                        self.assertNotIn("审阅",record["cache"])
                        job=self.run_job("继续研究")
                    self.assertEqual(job["state"],"completed")
                    self.assertEqual(job["step_states"][sid]["calls"],5)
                    measure.assert_called_once()
                    export.assert_called_once()

    def test_retry_and_skill_requests_observe_each_token_charge(self):
        name=self.add_skill("resource-check","Use details.",{"references/data.md":"Example"})
        for answer,usage in [('{"skill_resources":[{"skill":"resource-check","path":"references/data.md"}]}',[9,1]),
                             ('{"wrong":"field"}',[8,2]),('{"wrong":"field"}',[])]:
            with self.subTest(answer=answer,usage=usage):
                cfg={"steps":{"plan.propose":{"skills":[name],"required_fields":["hypothesis"],"max_retries":2}}}
                with patch.object(cycle.usage_log,"measured",return_value=(answer,usage,None)) as measured:
                    job=self.run_job("离线自主研究 demo.csv",budget=10,overrides=cfg)
                measured.assert_called_once()
                self.assertEqual((job["state"],job["calls"],job["tokens"],job["unknown"]),
                                 ("limit",1,sum(usage),int(not usage)))

    def test_transport_retry_cannot_pass_study_budget(self):
        def ask(session,route,prompt,packet):
            with cycle.usage_log.attempt("test","model",{},session.cancel):
                cycle.usage_log.tokens(8,1)
                cycle.usage_log.tokens(8,2)
                cycle.usage_log.retry()
                raise AssertionError("budget exhausted")
        with patch.object(cycle.desktop,"_ask",side_effect=ask):
            job=self.run_job("离线自主研究 demo.csv",budget=10)
        self.assertEqual((job["state"],job["calls"],job["tokens"],job["unknown"]),("limit",1,10,0))

    def test_another_process_cannot_resume_or_overwrite_running_study(self):
        import subprocess,sys
        job,_=cycle._prepare_start(self.s,"离线自主研究",{})
        runner=cycle.Cycle(self.s,job)
        runner.publish()
        original=runner.path.read_bytes()
        # A separate interpreter holds the same lock used by a live worker.
        script=("import sys\nfrom pathlib import Path\nfrom oggi.agents.research import cycle\n"
                "with cycle._claim(Path(sys.argv[1]),sys.argv[2]):\n print('ready',flush=True)\n sys.stdin.readline()")
        with subprocess.Popen([sys.executable,"-B","-c",script,str(self.root),job["id"]],
                              cwd=Path(__file__).resolve().parents[1],
                              stdout=subprocess.PIPE,stdin=subprocess.PIPE,text=True) as proc:
            try:
                self.assertEqual(proc.stdout.readline().strip(),"ready")
                self.assertEqual(cycle.history(self.root)[0]["state"],"running")
                with self.assertRaisesRegex(ValueError,"原对话"):
                    cycle.set_job_limits(self.s,dict(job_id=job["id"],minutes=123))
                with self.assertRaisesRegex(ValueError,"原对话"):
                    cycle.handle(self.s,"继续研究",{})
                self.assertEqual(runner.path.read_bytes(),original)
            finally:
                proc.stdin.close()
                proc.wait(timeout=10)
        self.assertEqual(cycle.history(self.root)[0]["state"],"paused")
        self.assertEqual(cycle.set_job_limits(self.s,dict(job_id=job["id"],minutes=123))["minutes"],123)

    def test_draft_token_invalidated_by_skill_edit_and_config_update(self):
        name = self.add_skill("editable-skill", "Original rule v1.")
        with patch.object(cycle.desktop, "_ask", side_effect=AssertionError("draft must not call models")):
            payload = cycle.create_draft(self.s, {"message": "离线自主研究 demo.csv",
                                                 "overrides": {"steps": {"manuscript.draft": {"skills": [name]}}}})
        draft = payload["active_draft"]
        token = draft["approval_token"]
        self.assertEqual(len(token), 64)
        self.assertEqual(pipeline.load_draft(self.root, draft["draft_id"])["state"], "draft")

        # Skill file edit changes live digest and invalidates the previously issued approval token.
        self.installed[name].write_text(
            "---\nname: editable-skill\ndescription: editable-skill desc\n---\nOriginal rule v1. CHANGED RULE v2.",
            encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "已变化"):
            cycle.approve_draft(self.s, {"draft_id": draft["draft_id"], "token": token})

        updated = pipeline.update_draft_overrides(self.root, draft["draft_id"], {"steps": {
            "manuscript.draft": {"skills": [name], "must_include": ["Draft"]}}})
        self.assertNotEqual(updated["approval_token"], token)
        with self.assertRaisesRegex(ValueError, "已变化"):
            cycle.approve_draft(self.s, {"draft_id": draft["draft_id"], "token": token})

        with patch.object(cycle.desktop, "_ask", side_effect=[PROPOSAL, "Draft body", ACCEPT]):
            cycle.approve_draft(self.s, {"draft_id": draft["draft_id"], "token": updated["approval_token"]})
        job = cycle.history(self.root)[0]
        self.assertEqual(job["state"], "completed", job["stage"])
        self.assertEqual(pipeline.load_draft(self.root, draft["draft_id"])["state"], "approved")
        self.assertEqual(pipeline.list_drafts(self.root), [])
        with patch.object(cycle.desktop, "_ask") as ask:
            with self.assertRaisesRegex(ValueError, "已批准"):
                cycle.approve_draft(self.s, {"draft_id": draft["draft_id"], "token": updated["approval_token"]})
            ask.assert_not_called()

    def test_approval_rejects_missing_token_and_changed_inputs(self):
        name = self.add_skill("review-skill", "Review evidence.", {"references/example.md": "original"})
        image = self.root / "example.png"
        image.write_bytes(b"original")
        draft = cycle.create_draft(self.s, {
            "message": "离线自主研究 demo.csv", "files": [image.name],
            "overrides": {"steps": {"manuscript.draft": {"skills": [name]}}},
        })["active_draft"]
        request = {"draft_id": draft["draft_id"], "token": draft["approval_token"]}
        ref = self.installed[name].parent / "references" / "example.md"
        with patch.object(cycle.desktop, "_ask") as ask:
            with self.assertRaisesRegex(ValueError, "已变化"):
                cycle.approve_draft(self.s, {"draft_id": draft["draft_id"]})
            for file in (image, ref):
                original = file.read_bytes()
                file.write_bytes(b"modified")
                with self.assertRaisesRegex(ValueError, "已变化"):
                    cycle.approve_draft(self.s, request)
                file.write_bytes(original)
            with patch.dict(self.s.api, {"base_url": "http://localhost:8001/v1"}):
                with self.assertRaisesRegex(ValueError, "地址已切换"):
                    cycle.approve_draft(self.s, request)
            self.s.permission_policy.set_mode("read_only")
            with self.assertRaises(PermissionError):
                cycle.approve_draft(self.s, request)
            self.s.permission_policy.set_mode("standard")
            pipeline.discard_draft(self.root, draft["draft_id"])
            with self.assertRaisesRegex(ValueError, "已批准或丢弃"):
                cycle.approve_draft(self.s, request)
            ask.assert_not_called()

    def test_chat_plan_only_and_resume_skill_change(self):
        with patch.object(cycle.desktop, "_ask", side_effect=AssertionError("no model on plan")):
            self.assertTrue(cycle.handle(self.s, "/research --plan 离线研究 demo.csv", {}))
        drafts = pipeline.list_drafts(self.root)
        self.assertEqual(len(drafts), 1)
        self.assertEqual(cycle.history(self.root), [])
        self.assertTrue(any(k == "research_plan_draft" for k, _ in self.events))

        # Seed a paused run, then bind a skill to review only and resume.
        def pause(*_):
            self.s.cancel.set()
            raise InterruptedError

        def first(session, route, prompt, packet):
            if "Review independently" in prompt:
                return pause()
            if "Address the approved_question" in prompt:
                return PROPOSAL
            return "draft1"

        with patch.object(cycle.desktop, "_ask", side_effect=first):
            job = self.run_job()
        self.assertEqual(job["state"], "paused")
        self.s.cancel.clear()
        self.add_skill("review-lens", "REVIEW_LENS_SKILL_RULE")
        saved = pipeline.save_overrides(self.root, {"steps": {"review.independent": {"skills": ["review-lens"]}}})
        self.assertEqual(pipeline.override_stats(saved)["steps_with_skills"], 1)
        with patch.object(cycle.desktop, "_ask", return_value=ACCEPT) as call:
            result = self.run_job("继续研究")
        self.assertEqual(result["state"], "completed")
        call.assert_called_once()
        self.assertIn("REVIEW_LENS_SKILL_RULE", call.call_args.args[2])

    def test_gui_unlimited_rounds_hot_update_and_resume_from_limit(self):
        self.assertIsNone(cycle.limits("自主研究，不限轮数")["limit"])
        self.assertEqual(cycle.limits("开始自主研究，20 轮")["limit"], 20)
        self.assertEqual(cycle.limits("开始自主研究，两轮")["limit"], 2)
        job_draft, notice = cycle._prepare_start(self.s, "离线自主研究 demo.csv",
                                                 {"limit": None, "minutes": None, "budget": None})
        self.assertIsNone(notice)
        self.assertIsNone(job_draft["limit"])
        self.assertIsNone(job_draft["minutes"])
        self.assertIsNone(job_draft["budget"])
        for bad in ({"limit": 0}, {"limit": True}, {"minutes": 0}, {"budget": -5}):
            with self.assertRaises(ValueError):
                cycle._prepare_start(self.s, "离线自主研究 demo.csv", bad)
        with self.assertRaises(ValueError):
            cycle._prepare_start(self.s, "/discover urban heat", {"limit": None})

        # Truly unbounded rounds: 3 revise rounds then accept on round 4 (default would stop at 3).
        def ask_round4(session, route, prompt, packet):
            if "Address the approved_question" in prompt:
                return PROPOSAL
            if "full working manuscript" in prompt:
                return f"# Draft round {packet['round']} [S1]"
            if "Review independently" in prompt:
                if packet["round"] < 4:
                    return json.dumps({"decision": "revise", "issues": "continue", "next": "check",
                                       "experiments": [{"kind": "summary", "source": "S1", "x": "value"}]})
                return ACCEPT
            raise AssertionError("unexpected model call")

        with patch.object(cycle.desktop, "_ask", side_effect=ask_round4):
            self.assertTrue(cycle.handle(self.s, "离线自主研究 demo.csv",
                                         {"limit": None, "minutes": 60}))
        j4 = max(cycle.history(self.root), key=lambda x: x["calls"])
        self.assertEqual(j4["state"], "completed", j4["stage"])
        self.assertEqual((j4["limit"], j4["round"]), (None, 4))
        draft_mds = sorted(p.name for p in (self.root / "manuscripts").glob("*-draft*.md"))
        self.assertGreaterEqual(len(draft_mds), 4, draft_mds)

        # Finite round cap stops at limit; raising cap via set_job_limits resumes at next round.
        from oggi.agents.agents.conversation import Session
        s2 = Session(self.root, lambda k, p: self.events.append((k, p)), mode="api")
        s2.api = dict(self.s.api)
        s2.model = self.s.model
        s2.session_id = "limit-resume-session"

        def revise_first(session, route, prompt, packet):
            if "Address the approved_question" in prompt:
                return PROPOSAL
            if "full working manuscript" in prompt:
                return "Draft limit test [S1]"
            if "Review independently" in prompt:
                if packet["round"] == 1:
                    return json.dumps({"decision": "revise", "issues": "more", "next": "check",
                                       "experiments": [{"kind": "summary", "source": "S1", "x": "value"}]})
                return ACCEPT
            raise AssertionError("unexpected call")

        with patch.object(cycle.desktop, "_ask", side_effect=revise_first):
            cycle.handle(s2, "离线自主研究 demo.csv", {"limit": 1, "minutes": 60})
        lim_job = next(x for x in cycle.history(self.root) if x["session"] == "limit-resume-session")
        self.assertEqual((lim_job["state"], lim_job["round"]), ("limit", 1))
        with self.assertRaises(ValueError):
            cycle.set_job_limits(s2, {"job_id": lim_job["id"], "limit": 1})
        res = cycle.set_job_limits(s2, {"job_id": lim_job["id"], "limit": 3})
        self.assertFalse(res["live"])
        self.assertEqual(res["limit"], 3)
        with patch.object(cycle.desktop, "_ask", return_value=ACCEPT) as call:
            cycle.handle(s2, "继续研究", {})
        done = next(x for x in cycle.history(self.root) if x["id"] == lim_job["id"])
        self.assertEqual((done["state"], done["round"]), ("completed", 2))
        # Resuming after a round-limit stop starts fresh round 2 (propose + draft + review).
        self.assertEqual(call.call_count, 3)

        # Live adjustment mutates the running in-memory job immediately.
        s2.research_job = {"id": lim_job["id"], "state": "running", "round": 2, "limit": 3,
                           "minutes": 60, "budget": 5000, "events": [], "files": [], "models": [],
                           "session": s2.session_id, "workspace": str(self.root), "goal": "live",
                           "step_states": {}, "step_artifacts": {}}
        live_res = cycle.set_job_limits(s2, {"job_id": lim_job["id"], "unlimited_rounds": True,
                                            "minutes": None, "budget": None})
        self.assertTrue(live_res["live"])
        self.assertIsNone(s2.research_job["limit"])
        self.assertIsNone(s2.research_job["minutes"])
        self.assertIsNone(s2.research_job["budget"])
        s2.research_job = None

    def test_bundle_budget_and_output_validator(self):
        cfg = pipeline.default_override("manuscript.draft")
        cfg.update(output_format="markdown", must_avoid=["todo later"], must_include=["[S1]"])
        self.assertEqual(pipeline.validate_output(cfg, "# Title\nClaim [S1]."), [])
        self.assertTrue(pipeline.validate_output(cfg, '{"text":"[S1]"}'))
        self.assertTrue(pipeline.validate_output(cfg, "# Title\n[S1] todo later"))
        self.assertTrue(pipeline.validate_output(cfg, "# Title"))

    def test_changed_prompt_invalidates_later_cached_steps(self):
        def run(runner):
            job = runner.job
            job["cache"].update({"提出假设": {"0": "stale"}, "审阅": {"0": "stale review"}, "analysis": {}})
            job["call_meta"] = {"提出假设": {"0": {"digest": "old"}}}
            self.assertEqual(runner.calls("提出假设", [0], "revised prompt", {}), [PROPOSAL])
            self.assertNotIn("审阅", job["cache"])
            self.assertNotIn("analysis", job["cache"])
            return "completed", "测试通过"

        with patch.object(cycle.Cycle, "run", run), patch.object(cycle.desktop, "_ask", return_value=PROPOSAL):
            job = self.run_job()
        self.assertEqual(job["state"], "completed", job["stage"])

    def test_time_limit_resumes_same_round_with_saved_cache(self):
        def interrupt(runner):
            runner.job["cache"]["draft"] = {"0": "Saved draft"}
            raise InterruptedError("达到时间预算")

        with patch.object(cycle.Cycle, "run", interrupt):
            job = self.run_job(limit=1)
        self.assertEqual((job["state"], job["round"]), ("limit", 1))
        cycle.set_job_limits(self.s, {"job_id": job["id"], "minutes": None})

        def finish(runner):
            self.assertEqual(runner.job["round"], 1)
            self.assertEqual(runner.job["cache"]["draft"]["0"], "Saved draft")
            return "completed", "测试通过"

        with patch.object(cycle.Cycle, "run", finish):
            cycle.handle(self.s, "继续研究", {})
        self.assertEqual(cycle.history(self.root)[0]["state"], "completed")


if __name__ == "__main__":
    unittest.main()

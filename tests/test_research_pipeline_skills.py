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
        with patch.object(cycle.Cycle,"run",return_value=("completed","ok")) as study:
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
            study.assert_called_once()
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

        def check_sources(runner):
            self.assertTrue((self.root / "lengths.tsv").is_file())
            self.assertEqual(runner.job["workflow_run"]["status"], "completed")
            self.assertIn("lengths.tsv", [s["name"] for s in runner.job["sources"]])
            return "completed", "Verified"

        with patch.object(cycle.Cycle, "run", check_sources):
            cycle.approve_draft(self.s, dict(draft_id=draft["draft_id"], token=draft["approval_token"]))
        self.assertEqual(cycle.history(self.root)[0]["state"], "completed")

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

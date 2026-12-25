import contextlib
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents import tui_bridge
from oggi.agents.agents import checkpoint
from oggi.agents.agents.conversation import Session
from oggi.agents.agents.interpretation import evidence
from oggi.agents.analysis_dag.plan import validate
from oggi.plugins import plant_sources


class AgentWorkbenchTests(unittest.TestCase):
    def test_empty_chat_cannot_replace_a_manual_checkpoint(self):
        with TemporaryDirectory() as tmp:
            session = Session(Path(tmp), lambda *_: None)
            session.say("Existing research question", "user")
            session.turn("/save")
            original = checkpoint.location(session).read_bytes()
            session.turn("/new")
            with self.assertRaisesRegex(ValueError, "empty"):
                session.turn("/save")
            self.assertEqual(original, checkpoint.location(session).read_bytes())

    def test_automatic_conversations_persist_per_workspace_and_restore_without_consent(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
            root = Path(tmp).resolve() / "project"
            root.mkdir()
            other = root.parent / "another"
            other.mkdir()
            events = []
            session = Session(root, lambda k, p: events.append((k, p)), mode="chatgpt")
            session.model = "fixture"
            session.model_efforts[session.effort_key()] = "high"
            session.turn("/workspace")
            session.turn("/pwd")
            self.assertFalse(checkpoint.store().exists())
            with patch("oggi.agents.llm.chatgpt.completion", return_value='{"action":"reply","text":"Outline"}'):
                session.turn("/plan 样例文件检查")
                first = session.session_id
                session.turn("refine")
                self.assertEqual(len(checkpoint.choices(root)["chats"]), 1)
                session.turn("/new")
                self.assertEqual((session.history, session.steps, session.plan_mode), ([], [], False))
                self.assertEqual((session.mode, session.model, session.effort), ("chatgpt", "fixture", "high"))
                session.turn("Second question")
            self.assertFalse((root / ".oggi").exists())
            self.assertEqual(checkpoint.choices(other)["chats"], [])
            restarted = Session(root, lambda k, p: events.append((k, p)))
            restarted.turn("/resume")
            self.assertEqual(events[-1][0], "chats_open")
            rows = events[-1][1]["chats"]
            self.assertEqual([r["title"] for r in rows], ["Second question", "样例文件检查"])
            restarted.turn("/resume " + first)
            self.assertTrue(restarted.plan_mode)
            self.assertEqual((restarted.last_reply, len(restarted.history)), ("Outline", 4))
            self.assertIsNone(restarted.review_id)
            self.assertIn(root, checkpoint.recent_workspaces())
            with self.assertRaises(ValueError):
                restarted.turn("/resume ../../anything")
            self.assertEqual(restarted.session_id, first)

    def test_unreadable_record_and_failed_autosave_leave_history_intact(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
            root = Path(tmp).resolve()
            events = []
            s = Session(root, lambda k, p: events.append((k, p)), mode="chatgpt")
            s.model = "fixture"
            with patch("oggi.agents.llm.chatgpt.completion", return_value='{"action":"reply","text":"ok"}'):
                s.turn("hello")
                path = checkpoint.folder(root) / (s.session_id + ".json")
                saved = path.read_bytes()
                if os.name == "posix":
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with patch.object(checkpoint.os, "replace", side_effect=OSError("full")):
                    s.turn("again")
                self.assertIn("Could not save", events[-1][1]["item"]["text"])
                self.assertEqual(saved, path.read_bytes())
                self.assertEqual(len(s.history), 4)
            broken = path.with_name("a" * 32 + ".json")
            broken.write_text("{")
            items = checkpoint.choices(root)
            self.assertEqual((len(items["chats"]), items["skipped"]), (1, 1))
            with self.assertRaises(ValueError):
                s.turn("/resume " + broken.stem)
            self.assertEqual(len(s.history), 4)

    def test_panel_summary_follows_recorded_matrix_with_custom_filename(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "panel.txt").write_text("Family\tA\tB\nF1\t1\t2\nF2\t0\t3\nF3\t0\t0\n")
            (root / "interpretation.json").write_text("{}")
            result = {"status": "completed", "interpretation": "interpretation.json",
                      "steps": [{"tool": "family-counts", "status": "completed", "outputs": ["panel.txt"]}]}
            self.assertEqual(evidence(result, root), {"panel.txt": {
                "assemblies_in_matrix": 2, "family_rows": 3, "assigned_loci": 6, "pan_families_in_panel": 2,
                "core_families_in_panel": 1, "families_observed_in_one_assembly": 1,
                "families_by_number_of_occupied_assemblies": {0: 1, 1: 1, 2: 1}}})

    def test_pan_core_means_match_every_subset_and_exclude_unassessed_families(self):
        import itertools
        import numpy as np
        from matplotlib.figure import Figure
        from oggi.plugins.figures import matrix_plot

        counts = np.array([[2, 0, 1, 0], [1, 1, 1, 1], [0, 0, 0, 0], [0, 0, 3, 0]])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "panel.tsv"
            lines = ["family\tA\tB\tC\tD"]
            for i, row in enumerate(counts):
                lines.append("\t".join([f"F{i}", *map(str, row)]))
            path.write_text("\n".join([*lines, "unknown\t0\t0\tNA\t5"]))
            ax = Figure().subplots()
            matrix_plot(ax, path, "pan-core")
            pan, core = (line.get_ydata() for line in ax.lines)
            for k in range(1, 5):
                subsets = [counts[:, idx] > 0 for idx in itertools.combinations(range(4), k)]
                self.assertAlmostEqual(pan[k - 1], np.mean([a.any(axis=1).sum() for a in subsets]))
                self.assertAlmostEqual(core[k - 1], np.mean([a.all(axis=1).sum() for a in subsets]))
    def test_busy_bridge_accepts_followups_before_first_reply(self):
        started, release, finished = threading.Event(), threading.Event(), threading.Event()
        seen = []
        def turn(session, text, *, allow_run):
            seen.append((text, allow_run))
            if text == "first":
                started.set()
                self.assertTrue(release.wait(3))
                session.review_id = "1"
            session.model_context.model_activity("thought for " + text)
            session.say("reply for " + text)
            if text == "second":
                finished.set()
        def submit(text, delivery="queue"):
            return json.dumps({"command_type": "submit_user_turn", "payload": {"message": text, "delivery": delivery}})
        def inputs():
            yield submit("first")
            self.assertTrue(started.wait(3))
            yield submit("second")
            yield submit("third", "next")
            release.set()
            self.assertTrue(finished.wait(3))
        with TemporaryDirectory() as tmp, patch.object(sys, "argv", ["bridge", "--startup-config",
                json.dumps({"workspace": tmp})]), patch.object(sys, "stdin", inputs()), \
                patch.object(Session, "turn", turn), contextlib.redirect_stdout(io.StringIO()) as output:
            tui_bridge.main()
        self.assertEqual(seen, [("first", True), ("third", False), ("second", False)])
        events = [json.loads(line) for line in output.getvalue().splitlines()]
        for i, text in enumerate(("first", "second", "third"), 1):
            own = [e for e in events if e["payload"].get("turn_id") == i]
            self.assertEqual([e["payload"]["text"] for e in own if e["event_type"] == "thinking_delta"], ["thought for " + text])
            self.assertEqual([e["payload"]["item"]["text"] for e in own if e["event_type"] == "transcript_delta"], [text, "reply for " + text])
        self.assertEqual([x["payload"]["count"] for x in events if x["event_type"] == "queued_input_update"], [1,2,1,0])
        self.assertEqual([x["payload"]["item"]["text"] for x in events if x["event_type"] == "transcript_delta"
                          and x["payload"]["item"]["role"] == "user"], ["first", "second", "third"])

    def test_checkpoint_restores_draft_without_prior_consent(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = Session(root, lambda *_: None)
            first.say("Compare accessions", "user")
            first.steps = validate([{"tool":"fetch-plant", "args":["--dataset-doi","10.1234/test"]}])
            first.review_id = "2"
            first.turn("/save")
            second = Session(root, lambda *_: None)
            second.turn("/resume saved")
            self.assertEqual(first.steps, second.steps)
            self.assertEqual(first.history, second.history)
            self.assertIsNone(second.review_id)

    def test_resume_keeps_early_turns_full_messages_and_thinking_callback(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            s = Session(root, lambda *_: None)
            for i in range(18):
                s.say(f"Question {i}", "user")
                s.say("长" * 4100, markdown=True)
            s.turn("/save")
            events = []
            restored = Session(root, lambda k, p: events.append(k))
            restored.turn("/resume saved")
            self.assertEqual(restored.history, s.history)
            self.assertIn("transcript_reset", events)
            restored.model_context.model_activity("new fragment")
            self.assertEqual(events[-1], "thinking_delta")

    def test_paper_relationships_exclude_incidental_citations(self):
        doi = "10.1234/paper"
        def rows(query):
            return [{"doi":"10.1234/"+kind,"title":"title","url":"https://example.org",
                     "relations":[{"relationType":kind,"relatedIdentifier":doi}]} for kind in ("IsSupplementTo","References")]
        with patch.object(plant_sources, "dataset_rows", side_effect=rows), patch.object(plant_sources, "paper_record", return_value=[]), \
             patch.object(plant_sources, "availability", side_effect=OSError("unavailable")):
            result = plant_sources.lookup("paper", doi)
        self.assertEqual([r["doi"] for r in result["linked_dataset_records"]], ["10.1234/IsSupplementTo"])
        self.assertIn("availability", result["errors"])

    def test_literature_combines_indexes_and_retains_partial_results(self):
        doi = "10.1234/example"
        def read(url):
            if url.startswith(plant_sources.PMC):
                return {"resultList": {"result": [{"title": "Plant evolution", "doi": doi, "id": "1", "source": "MED"}]}}
            return {"message": {"items": [{"title": ["Plant evolution"], "DOI": doi.upper()}]}}
        with patch.object(plant_sources, "read", side_effect=read):
            papers = plant_sources.lookup("literature", "plant evolution")["papers"]
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]["indexed_by"], ["Europe PMC", "Crossref"])
        self.assertEqual(papers[0]["url"], "https://doi.org/" + doi)
        with patch.object(plant_sources, "read", side_effect=lambda u: read(u) if u.startswith(plant_sources.PMC)
                          else (_ for _ in ()).throw(OSError("offline"))):
            partial = plant_sources.literature("plant evolution")
        self.assertEqual(len(partial["papers"]), 1)
        self.assertIn("Crossref", partial["errors"])

    def test_targeted_passages_include_late_paragraphs_captions_and_table_headers(self):
        from oggi.plugins import paper_evidence
        from xml.etree.ElementTree import fromstring
        xml = fromstring("<article><body><sec id='r'><title>Results</title><p>" + "filler " * 400 +
              "The measured subgroup contained 415 objects.</p><fig id='f2'><label>Fig. 2</label>"
              "<caption><p>Private classes within the subgroup.</p></caption></fig>"
              "<table-wrap id='t3'><label>Table 3</label><table><thead><tr><th>Group</th><th>Subset</th></tr>"
              "</thead><tbody><tr><td>Western</td><td>66</td></tr></tbody></table></table-wrap>"
              "</sec></body></article>")
        pmc = {"resultList": {"result": [{"doi": "10.1234/test", "pmcid": "PMC123"}]}}
        paper_evidence.article.cache_clear()
        self.addCleanup(paper_evidence.article.cache_clear)
        with patch.object(paper_evidence, "read", side_effect=[pmc, xml]) as req:
            for query, anchor, text in [("415 objects", "r", "415 objects"), ("private classes", "f2", "Private"),
                                        ("Western", "t3", "Group | Subset")]:
                result = plant_sources.lookup("fulltext", "10.1234/test", query)
                top = result["sections"][0]
                self.assertIn(text, top["excerpt"])
                self.assertTrue(top["url"].endswith("#" + anchor))
            self.assertEqual(plant_sources.lookup("fulltext", "10.1234/test", "unmentioned")["sections"], [])
            self.assertEqual(req.call_count, 2)

    def test_pubmed_abstract_verifies_doi_before_using_record(self):
        from xml.etree.ElementTree import fromstring
        xml = fromstring("<PubmedArticleSet>" + "".join(
            f"<PubmedArticle><MedlineCitation><Article><ArticleTitle>Study</ArticleTitle>"
            f"<Abstract><AbstractText>{text}</AbstractText></Abstract></Article></MedlineCitation>"
            f"<PubmedData><ArticleIdList><ArticleId IdType='doi'>{doi}</ArticleId></ArticleIdList>"
            f"</PubmedData></PubmedArticle>" for doi, text in [("10.1234/other", "Unrelated"), ("10.1234/a", "Verified")])
            + "</PubmedArticleSet>")
        with patch.object(plant_sources, "read", side_effect=[OSError("timeout"), {"esearchresult": {"idlist": ["1","2"]}}, xml]):
            result = plant_sources.lookup("abstract", "10.1234/a")
        self.assertEqual((result["abstract_source"], result["abstract"]), ("PubMed", "Verified"))

    def test_missing_abstract_falls_back_to_crossref(self):
        responses = [OSError("timeout"), {"esearchresult": {"idlist": []}}, {"message": {"title": ["Plant evolution"], "abstract": "<p>Two families.</p>"}}]
        with patch.object(plant_sources, "read", side_effect=responses):
            result = plant_sources.lookup("abstract", "10.1234/example")
        self.assertEqual(result["abstract"], "Two families.")
        self.assertIn("Europe PMC", result["errors"])

    def test_figshare_reads_versioned_record_without_downloading(self):
        with patch.object(plant_sources, "read", return_value={"files":[{"name":"annotation.gff",
                "download_url":"https://example.org/file","size":17}]}) as request:
            data = plant_sources.lookup("dataset", "10.6084/m9.figshare.1234.v2")
        request.assert_called_once_with("https://api.figshare.com/v2/articles/1234/versions/2")
        self.assertEqual(data["files"][0]["bytes"], 17)

    def test_interpretation_uses_only_completed_member_tables(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"gene_to_assembly.tsv").write_text("A1\tA\nA2\tA\nB1\tB\n")
            result = {"steps":[{"outputs":["gene_to_assembly.tsv"],"status":"failed"}]}
            self.assertEqual(evidence(result, root), {})
            result["steps"][0]["status"] = "completed"
            self.assertEqual(evidence(result, root)["gene_to_assembly.tsv"]["members_by_observed_assembly"], {"A":2,"B":1})

    def test_output_container_requires_fresh_declared_file(self):
        from oggi.agents.execution.executor import file_version, verify_outputs
        with TemporaryDirectory() as tmp:
            root = Path(tmp); folder = root/"hits"; folder.mkdir()
            member = folder/"members.fa"; member.write_text("old")
            before = {member: file_version(member)}
            with self.assertRaisesRegex(ValueError, "members.fa"):
                verify_outputs([folder, member], before)
            member.write_text("new sequence")
            verify_outputs([folder, member], before)
            with self.assertRaisesRegex(ValueError, "hits"):
                verify_outputs([folder], {})

    def test_tree_and_synteny_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"inferred").write_text("((a:1,b:1)0.95:1,c:2);")
            pairs = "job.known_pairs.collinearity.tsv"
            (root/pairs).write_text("assembly_1\tassembly_2\tin_collinear_block\nA\tB\tTrue\nB\tA\tFalse\n")
            result = {"steps":[{"tool":"FastTree","stdout":"inferred","status":"completed"},
                               {"tool":"subcoli","outputs":[pairs],"status":"completed"}]}
            data = evidence(result, root)
            self.assertEqual(data["inferred"]["tip_count"],3)
            self.assertEqual(data["inferred"]["two_tip_groups_in_supplied_topology"],
                             [{"tips":["a","b"],"node_label":.95}])
            self.assertEqual(data[pairs]["by_assembly_pair"],[{"assemblies":("A","B"),"tested":2,"in_blocks":1}])

    def test_mcp_client_config_formats_and_filters(self):
        from oggi.plugins.mcp_config import servers, allowed_tool, http_headers
        with TemporaryDirectory() as tmp, patch.dict("os.environ", {"OGGI_TEST_TOKEN":"fixture"}):
            path = Path(tmp)/"config.toml"
            path.write_text('[mcp_servers.test]\nurl="https://example.org/mcp"\n'
                            'enabled_tools=["count","read"]\ndisabled_tools=["read"]\n'
                            'bearer_token_env_var="OGGI_TEST_TOKEN"\n[mcp_servers.other]\nenabled=false\n')
            with patch.dict("os.environ", {"OGGI_MCP_CONFIG":str(path)}):
                config = servers(); self.assertEqual(list(config), ["test"])
                self.assertTrue(allowed_tool(config["test"], "count"))
                self.assertFalse(allowed_tool(config["test"], "read"))
                self.assertFalse(allowed_tool(config["test"], "missing"))
                self.assertEqual(http_headers(config["test"])["Authorization"], "Bearer fixture")
            for filename, key, spec, transport in [
                    ("mcp.json", "servers", {"type":"http", "url":"https://example.org/mcp"}, "http"),
                    ("settings.json", "mcpServers", {"url":"https://example.org/sse"}, "sse"),
                    ("settings.json", "mcpServers", {"httpUrl":"https://example.org/mcp"}, "http")]:
                path = Path(tmp)/filename; path.write_text(json.dumps({key:{"test":spec}}))
                with patch.dict("os.environ", {"OGGI_MCP_CONFIG":str(path)}):
                    self.assertEqual(servers()["test"]["type"], transport)

    def test_counts_include_only_assessed_assemblies_and_reject_duplicate_loci(self):
        from argparse import Namespace
        from oggi.plugins import family_counts
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            members = root/"members"; members.write_text("g1\tA\ng2\tA\n")
            manifest = root/"assemblies"; manifest.write_text("assembly\tpep\tbed\nB\tb.fa\tb.bed\nA\ta.fa\ta.bed\n")
            out = root/"counts"
            args = Namespace(members=members, clusters=None, assessed_manifest=manifest, label="F", output=out)
            family_counts.run(args)
            self.assertEqual(out.read_text().splitlines(), ["Family\tB\tA", "F\t0\t2"])
            members.write_text("g1\tA\ng1\tA\n")
            with self.assertRaisesRegex(ValueError, "Repeated locus"):
                family_counts.run(args)

    def test_interpretation_keeps_scientific_request_after_consent(self):
        from oggi.agents.agents.interpretation import interpret
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root/".oggi/agent-runs/run-test"; folder.mkdir(parents=True)
            manifest = folder/"run.json"; manifest.write_text("{}")
            (root/"gene_to_assembly.tsv").write_text("g\tA\n")
            (root/"counts.pdf").write_bytes(b"%PDF-1.4")
            session = Session(root, lambda *_: None)
            session.draft_requests = ["Explain the simulated family."]
            session.history = [{"role":"user","content":"Run it."}]
            session.result = {"manifest":str(manifest),"status":"completed","steps":[
                {"tool":"identify","status":"completed","outputs":["gene_to_assembly.tsv"]},
                {"tool":"figure","status":"completed","outputs":["counts.pdf"]},
                {"tool":"figure","status":"failed","outputs":["other.pdf"]}]}
            with patch("oggi.agents.llm.provider.completion", return_value='{"action":"reply","text":"Observed one member."}') as model:
                interpret(session)
            payload = json.loads(model.call_args.args[1][-1]["content"])
            self.assertEqual(payload["request"], session.draft_requests[0])
            self.assertEqual(payload["verified_files"], ["gene_to_assembly.tsv", "counts.pdf"])
            report = json.loads((root/session.result["interpretation"]).read_text())
            self.assertEqual(report["verified_files"], payload["verified_files"])
            self.assertEqual(report["observations"]["gene_to_assembly.tsv"]["observed_members"],1)

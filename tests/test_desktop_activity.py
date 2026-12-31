"""Reasoning events must reach the UI before the final text and stay out of restored requests."""
from pathlib import Path
import io
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import chat_input, checkpoint
from oggi.agents.agents.conversation import Session
from oggi.agents.llm import provider, chatgpt, http_worker


class DesktopActivity(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,{"XDG_STATE_HOME":tmp.name,"XDG_CONFIG_HOME":tmp.name,"HOME":tmp.name},clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.events=[]
        self.session=self.fresh()

    def fresh(self):
        s=Session(self.root,lambda kind,p:self.events.append((kind,p)),mode="api")
        s.api=dict(provider="openai",base_url="http://localhost/v1",model="demo",api_key="example-private-credential")
        s.model="demo"
        s.desktop_activity=True
        return s

    def test_live_compatible_and_no_duplicate_at_completion(self):
        def post(url,body,**kw):
            self.assertTrue(body["stream"])
            self.assertNotIn("thinking",body)
            kw["activity"]("Checking ")
            kw["activity"]("counts.")
            kw["output_delta"]('{"action":"reply","text":"Two"}')
            return json.dumps({"choices":[{"message":{"content":"Two","reasoning_content":"Checking counts."}}]})
        with patch.object(provider,"_post_json",side_effect=post):
            self.session.turn("How many?")
        kinds=[k for k,_ in self.events]
        self.assertEqual(kinds.count("thinking_delta"),2)
        self.assertEqual(kinds.count("thinking_end"),1)
        self.assertLess(kinds.index("thinking_end"),kinds.index("answer_delta"))
        self.assertEqual(self.session.thinking_records[0]["text"],"Checking counts.")
        self.assertNotIn("Checking counts.",str(self.session.history))
        key=self.session.session_id
        restored=self.fresh()
        self.events.clear()
        checkpoint.switch(restored,self.root,key)
        shown=[(k,d) for k,d in self.events if k in ("thinking_end","transcript_delta") and d.get("restored")]
        self.assertEqual([k for k,d in shown],["transcript_delta","thinking_end","transcript_delta"])
        self.assertTrue(shown[1][1]["restored"])
        self.assertEqual(shown[1][1]["text"],"Checking counts.")
        with patch.object(provider,"completion",return_value="ok") as ask:
            restored.turn("Continue")
        self.assertNotIn("Checking counts.",str(ask.call_args.args))
        restored.turn("/save")
        self.assertNotIn("display_activity",checkpoint.read(self.root,"saved"))
        checkpoint.switch(restored,self.root,"new")
        self.assertFalse(restored.thinking_records)

    def test_no_empty_or_encrypted_activity(self):
        for data in [{},{"reasoning_content":" "},{"reasoning_details":[{"type":"reasoning.encrypted","data":"cipher"}]}]:
            answer=json.dumps({"choices":[{"message":dict(data,content="ok")}]})
            with patch.object(provider,"_post_json",return_value=answer):
                self.session.turn("Hello")
        self.assertFalse(self.session.thinking_records)
        self.assertNotIn("thinking_delta",[k for k,d in self.events])

    def test_sse_aliases_and_flush_order(self):
        events=[]
        chunks=[{"reasoning":"one"},{"reasoning_details":[{"type":"reasoning.summary","summary":" two"}]},
                {"content":"answer"}]
        lines=[b'data: '+json.dumps({"choices":[{"delta":d,"finish_reason":"stop" if "content" in d else None}]}).encode() for d in chunks]
        http_worker.read_chat_stream(lines,lambda d:events.append(("note",d)),lambda d:events.append(("text",d)))
        self.assertEqual("".join(v for k,v in events if k=="note"),"one two")
        self.assertEqual(events[-1],("text","answer"))

    def test_separate_steps_and_sensitive_record(self):
        answer=[{"content":'{"action":"list","path":"."}',"reasoning_content":"Looking for files."},
                {"content":"Done","reasoning_content":"example-private-credential"}]
        with patch.object(provider,"_post_json",side_effect=[json.dumps({"choices":[{"message":m}]}) for m in answer]):
            self.session.turn("Check files")
        self.assertEqual(len({x["id"] for x in self.session.thinking_records}),2)
        saved=checkpoint.read(self.root,self.session.session_id)
        self.assertNotIn("example-private-credential",str(saved))
        self.assertNotIn("Looking for files.",str(saved["history"]))

        restored = self.fresh()
        self.events.clear()
        checkpoint.switch(restored, self.root, self.session.session_id)
        rows = [(k, p) for k, p in self.events if p.get("restored")]
        self.assertEqual([k for k, _ in rows], ["transcript_delta", "thinking_end", "execution_detail",
                                               "thinking_end", "transcript_delta"])
        self.assertEqual(rows[2][1]["status"], "completed")
        self.assertTrue(rows[2][1]["title"].startswith("list"))
        self.assertNotIn("example-private-credential", str(rows))

    def test_activity_replay_uses_the_original_position_and_never_restarts_timers(self):
        s = self.session
        s.say("First", role="user")
        event = dict(id="read-1", title="read_text file.tsv", output="", error="", elapsed_ms=0)
        s.execution_detail(dict(event, status="running"))
        s.say("Inspecting the file")
        s.execution_detail(dict(event, status="failed", error="sample error", elapsed_ms=34))
        s.execution_detail(dict(event, id="unfinished", status="running"))
        checkpoint.autosave(s)
        self.events.clear()
        checkpoint.switch(self.fresh(), self.root, s.session_id)
        rows = [p for k, p in self.events if k == "execution_detail"]
        self.assertEqual([(r["after"], r["status"]) for r in rows], [(1, "failed"), (2, "cancelled")])
        self.assertEqual(rows[0]["error"], "sample error")
        self.assertTrue(all(r["restored"] for r in rows))

    def test_fork_and_edit_replay_only_prefix_activity_without_parent_usage(self):
        s = self.session
        s.say("First question", "user")
        options = {}
        s.attach_activity(options, "local")
        options["model_activity"]("Before reading")
        options["activity_end"]()
        tool = dict(id="read-1", title="read_text x", status="completed",
                    output="observed", error="", elapsed_ms=25)
        s.execution_detail(tool)
        options["model_activity"]("After reading")
        options["activity_end"]()
        s._trace(dict(kind="request", hit=5, miss=8))
        s.say("First answer")
        s.say("Future question", "user")
        s.execution_detail(dict(tool, id="second", output="Future output"))
        options["model_activity"]("Future reasoning")
        options["activity_end"]()
        s.say("Future answer")
        for row in s.trace:
            if row["kind"] == "thinking":
                row.pop("after", None)  # Legacy thinking rows are matched by id.
        for action in (dict(index=1), dict(index=2, edit=True)):
            with self.subTest(action=action):
                branch = chat_input.fork(s, action)
                saved = checkpoint.read(self.root, branch["id"])
                self.assertNotIn("Future", str(saved))
                self.events.clear()
                child = self.fresh()
                checkpoint.switch(child, self.root, branch["id"])
                self.assertEqual(child.request_usage()["requests"], 0)
                self.assertEqual([r["kind"] for r in child.trace],
                                 ["user", "thinking", "tool", "thinking", "assistant"])
                replay = [(k, p) for k, p in self.events if p.get("restored") and k != "transcript_delta"]
                self.assertEqual([k for k, _ in replay], ["thinking_end", "execution_detail", "thinking_end"])
                self.assertEqual(replay[1][1]["output"], "observed")
                self.assertTrue(all(type(p["started_at"]) is int for _, p in replay))
        first = chat_input.fork(s, dict(index=0))
        self.assertEqual([r["kind"] for r in checkpoint.read(self.root, first["id"])["trajectory"]], ["user"])
        empty = chat_input.fork(s, dict(index=0, edit=True))
        self.assertNotIn("First question", str(checkpoint.read(self.root, empty["id"])))

    def test_fork_omits_tool_results_that_arrived_after_the_cut(self):
        s = self.session
        s.say("First", "user")
        tool = dict(id="slow", title="read_text x", error="", elapsed_ms=0)
        s.execution_detail(dict(tool, status="running", output=""))
        s.say("In progress")
        s.execution_detail(dict(tool, status="completed", output="future output"))
        branch = chat_input.fork(s, dict(index=1))
        self.assertNotIn("future output", str(checkpoint.read(self.root, branch["id"])))

    def test_steering_anchors_each_segment_to_the_correct_message(self):
        s = self.session
        pending = []
        def drain():
            corrections = pending[:]
            pending.clear()
            for text in corrections:
                s.say(text, "user")
            return corrections
        s.drain_steers = drain
        def reply(url, body, **kwargs):
            if len(s.history) == 1:
                pending.append("Correction")
                thought, answer = "Before correction", "Discard this"
            else:
                thought, answer = "After correction", "Final"
            return json.dumps({"choices": [{"message": {"content": answer, "reasoning_content": thought}}]})
        with patch.object(provider, "_post_json", side_effect=reply):
            s.turn("Initial question")
        self.assertEqual([r["after"] for r in s.thinking_records], [1, 2])
        # Also recover the original desktop format with stale steering anchors.
        saved = checkpoint.read(self.root, s.session_id)
        saved.pop("summary", None)
        for row in saved["display_activity"]:
            row["after"] = 1
            row.pop("started_at", None)
        for row in saved["trajectory"]:
            if row["kind"] == "thinking":
                row.pop("after", None)
        checkpoint._write(checkpoint._path(self.root, s.session_id), saved)
        self.events.clear()
        resumed = self.fresh()
        checkpoint.switch(resumed, self.root, s.session_id)
        sequence = [p.get("item", p)["text"] for _, p in self.events if p.get("restored")]
        self.assertEqual(sequence, ["Initial question", "Before correction", "Correction", "After correction", "Final"])
        branch = chat_input.fork(resumed, dict(index=1))
        self.assertNotIn("After correction", str(checkpoint.read(self.root, branch["id"])))

    def test_cancel_preserves_partial_and_stops_timer(self):
        def post(*args,**kw):
            kw["activity"]("partial")
            self.session.cancel.set()
            raise InterruptedError
        with patch.object(provider,"_post_json",side_effect=post),self.assertRaises(InterruptedError):
            self.session.turn("Check")
        self.assertEqual(self.session.thinking_records[0]["status"],"cancelled")

    def test_chatgpt_summary_only_when_published(self):
        events=[{"type":"response.reasoning_summary_text.delta","delta":"brief"},
                {"type":"response.completed","response":{"status":"completed","output":[
                    {"type":"reasoning","summary":[{"type":"summary_text","text":"brief"}]},
                    {"type":"message","content":[{"type":"output_text","text":"answer"}]}]}}]
        notes=[]
        stream=io.BytesIO(b"".join(b"data: "+json.dumps(e).encode()+b"\n\n" for e in events))
        with patch.object(chatgpt,"_open",return_value=stream):
            answer=chatgpt.completion([],"test",threading.Event(),activity=notes.append)
        self.assertEqual(answer,"answer")
        self.assertEqual(notes,["brief"])

    @staticmethod
    def responses_stream(*events):
        return io.BytesIO(b"".join(b"data: "+json.dumps(e).encode()+b"\n\n" for e in events))

    def test_chatgpt_desktop_summary_with_effort_and_restore(self):
        s=self.session
        s.mode="chatgpt"
        s.model="sample"
        s.session_efforts[s.session_id,s.effort_key()]="high"
        s.chatgpt_catalog={"sample":{"levels":["default","high"],"summary":True}}
        note={"type":"summary_text","text":"Checked the source."}
        reasoning={"type":"reasoning","id":"r","summary":[note],"encrypted_content":"hidden"}
        stream=self.responses_stream(
            {"type":"response.reasoning_summary_text.delta","item_id":"r","output_index":0,"summary_index":0,"delta":"Checked "},
            {"type":"response.reasoning_summary_text.done","item_id":"r","output_index":0,"summary_index":0,"text":note["text"]},
            {"type":"response.reasoning_summary_part.done","item_id":"r","summary_index":0,"part":note},
            {"type":"response.output_item.done","output_index":0,"item":reasoning},
            {"type":"response.output_text.delta","delta":'{"action":"reply","text":"Final answer"}'},
            {"type":"response.completed","response":{"status":"completed","output":[reasoning]}})
        with patch.object(chatgpt,"_open",return_value=stream) as post:
            s.turn("Question")
        self.assertEqual(post.call_args.args[1]["reasoning"],{"effort":"high","summary":"auto"})
        kinds=[e for e,_ in self.events]
        self.assertLess(kinds.index("thinking_delta"),kinds.index("answer_delta"))
        self.assertEqual(len(s.thinking_records),1)
        self.assertEqual(s.thinking_records[0]["text"],note["text"])
        self.assertTrue(s.thinking_records[0]["summary"])
        self.assertEqual(s.history[-1]["content"],"Final answer")
        self.assertNotIn("hidden",str(self.events))
        restored=self.fresh()
        checkpoint.switch(restored,self.root,s.session_id)
        self.assertEqual(restored.thinking_records,s.thinking_records)
        self.assertNotIn("Checked the source",str(restored.history))

    def test_summary_request_and_model_capabilities(self):
        catalog={"models":[{"slug":"mode","visibility":"list","supports_reasoning_summaries":True,
            "supports_reasoning_summary_parameter":True,"default_reasoning_summary":"none"},
            {"slug":"no","visibility":"list","supports_reasoning_summary_parameter":False,
             "supports_reasoning_summaries":True}]}
        with patch.object(chatgpt,"_open",return_value=io.BytesIO(json.dumps(catalog).encode())):
            choices=chatgpt.model_catalog()
        self.assertTrue(choices["mode"]["summary"])
        self.assertFalse(choices["no"]["summary"])
        for opts,reason in [
            ({"activity":list().append},{"summary":"auto"}),
            ({"effort":"none","activity":list().append},{"effort":"none"}),
            ({"effort":"off","activity":list().append},{}),
            ({"effort":"high","summary_supported":False,"activity":list().append},{"effort":"high"}),
            ({},{})]:
            stream=self.responses_stream({"type":"response.output_text.delta","delta":"ok"},
                         {"type":"response.completed","response":{"status":"completed"}})
            with patch.object(chatgpt,"_open",return_value=stream) as post:
                chatgpt.completion([],"mode",threading.Event(),**opts)
                self.assertEqual(post.call_args.args[1].get("reasoning",{}),reason)

    def test_multiple_summary_parts_and_final_only(self):
        notes=[]
        stream=self.responses_stream(
            {"type":"response.reasoning_summary_text.delta","item_id":"a","delta":"First"},
            {"type":"response.reasoning_summary_text.done","item_id":"a","text":"First"},
            {"type":"response.output_text.delta","delta":"Body"},
            {"type":"response.completed","response":{"status":"completed","output":[
                {"id":"a","type":"reasoning","summary":[{"type":"summary_text","text":"First"},
                    {"type":"summary_text","text":"Second"}]},
                {"id":"b","type":"reasoning","summary":[{"type":"summary_text","text":"Third"}]}]}})
        with patch.object(chatgpt,"_open",return_value=stream):
            self.assertEqual(chatgpt.completion([],"example",threading.Event(),activity=notes.append),"Body")
        self.assertEqual("".join(notes),"First\n\nSecond\n\nThird")

    def test_summary_unsupported_fallback_only_for_specific_rejection(self):
        from urllib.error import HTTPError
        def rejection(code,param):
            return HTTPError("https://example.invalid",code,"Rejected",{},
                io.BytesIO(json.dumps({"error":{"param":param,"code":"unsupported_parameter"}}).encode()))
        stream=self.responses_stream({"type":"response.output_text.delta","delta":"ok"},
                    {"type":"response.completed","response":{"status":"completed"}})
        with patch.object(chatgpt.auth,"credential",return_value="test"), \
             patch.object(chatgpt.auth,"open_request",side_effect=[rejection(400,"reasoning.summary"),stream]) as post:
            answer=chatgpt.completion([],"example",threading.Event(),activity=list().append,effort="high")
            self.assertEqual(answer,"ok")
            self.assertEqual([json.loads(c.kwargs["body"])["reasoning"] for c in post.call_args_list],
                             [{"effort":"high","summary":"auto"},{"effort":"high"}])
        for code,param in [(400,"another"),(403,"reasoning.summary"),(429,"reasoning.summary")]:
            with patch.object(chatgpt.auth,"credential",return_value="test"), \
                 patch.object(chatgpt.auth,"open_request",side_effect=rejection(code,param)) as post:
                with self.assertRaises(ValueError):
                    chatgpt.completion([],"example",threading.Event(),activity=list().append)
                post.assert_called_once()

    def test_public_responses_opt_in_without_changing_custom_endpoint(self):
        for endpoint,requested in (("https://api.openai.com/v1",True),("https://other.invalid",False)):
            notes=[]
            body={"output":[{"type":"reasoning","summary":[{"type":"summary_text","text":"Compared inputs."}]},
                            {"type":"message","content":[{"type":"output_text","text":"done"}]}]}
            with patch.object(provider,"_post_json",return_value=json.dumps(body)) as post:
                provider.complete(dict(provider="responses",base_url=endpoint,api_key="",effort="high",
                                       model_activity=notes.append),"example",[])
                self.assertEqual(post.call_args.args[1]["reasoning"].get("summary"),"auto" if requested else None)
                self.assertEqual(notes,["Compared inputs."])

    def test_compatible_desktop_requests_summary_and_handles_sse_replays(self):
        session = self.session
        session.api["provider"] = "responses"
        part = {"type":"summary_text","text":"Reviewed inputs."}
        thought = {"id":"r","type":"reasoning","summary":[part],"encrypted_content":"do not display"}
        message = {"type":"message","content":[{"type":"output_text","text":"Done"}]}
        events = [
            {"type":"response.reasoning_summary_text.delta","item_id":"r","delta":"Reviewed "},
            {"type":"response.reasoning_summary_text.done","item_id":"r","text":part["text"]},
            {"type":"response.output_item.done","output_index":0,"item":thought},
            {"type":"response.completed","response":{"status":"completed","output":[thought, message]}},
        ]
        def post(url, body, **kw):
            self.assertTrue(body["stream"])
            self.assertEqual(body["reasoning"]["summary"], "auto")
            return json.dumps(http_worker.read_responses_stream(self.responses_stream(*events),kw["activity"]))
        with patch.object(provider, "_post_json", side_effect=post):
            session.turn("Check the inputs")
        self.assertEqual([row["text"] for row in session.thinking_records], [part["text"]])
        self.assertNotIn("do not display", str(self.events))
        self.assertNotIn(part["text"], str(session.history))
        self.assertEqual(session.history[-1]["content"], "Done")

    def test_summary_rejection_is_scoped_and_unavailable_status_restores(self):
        session = self.session
        session.api["provider"] = "responses"
        session.session_efforts[(session.session_id,session.effort_key())]="high"
        error = provider.ModelEndpointError("Unsupported",status=400,body='{"error":{"param":"reasoning.summary","code":"unsupported_parameter"}}')
        reply = json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":"Done"}]}]})
        with patch.object(provider, "_post_json", side_effect=[error, reply, reply]) as post:
            session.turn("First question")
            session.turn("Next question")
        self.assertEqual([call.args[1]["reasoning"] for call in post.call_args_list],
                         [{"effort":"high","summary":"auto"},{"effort":"high"},{"effort":"high"}])
        self.assertEqual([r["status"] for r in session.thinking_records],["unavailable","unavailable"])
        self.assertNotIn("unavailable",str(session.history))
        restored=self.fresh()
        checkpoint.switch(restored,self.root,session.session_id)
        self.assertEqual(restored.thinking_records,session.thinking_records)
        for status,body in [(403, "unsupported reasoning.summary"),(400, "unsupported other")]:
            failure=provider.ModelEndpointError("Error",status=status,body=body)
            with patch.object(provider,"_post_json",side_effect=failure) as post, self.assertRaises(provider.ModelEndpointError):
                provider.complete(dict(session.api,model_activity=lambda note:None,request_summary=True),"example",[])
            post.assert_called_once()

    def test_summary_items_without_indices_and_usage_only_completion(self):
        notes = []
        stream = self.responses_stream(
            {"type":"response.reasoning_summary_text.delta","item_id":"a","delta":"One"},
            {"type":"response.reasoning_summary_text.done","item_id":"b","text":"Two"},
            {"type":"response.output_text.delta","delta":"Do"},
            {"type":"response.output_text.done","text":"Done."},
            {"type":"response.completed","response":{"status":"completed","usage":{"input_tokens":12}}})
        response = http_worker.read_responses_stream(stream, notes.append)
        self.assertEqual("".join(notes), "One\n\nTwo")
        self.assertEqual(response["output"][0]["content"][0]["text"], "Done.")
        self.assertEqual(response["usage"]["input_tokens"], 12)

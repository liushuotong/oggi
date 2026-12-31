import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from oggi.agents.agents import checkpoint
from oggi.agents.agents.conversation import Session
from oggi.agents.llm import provider
from oggi.agents.llm.context import ModelContext, ToolReply


class CompactionTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name).resolve()
        env=patch.dict(os.environ, {"HOME":folder.name, "XDG_CONFIG_HOME":folder.name,
                                    "XDG_STATE_HOME":folder.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.session=self.fresh()

    def fresh(self):
        s=Session(self.root,lambda *a:None,mode="api")
        s.api=dict(provider="openai",base_url="http://localhost/v1",model="local",api_key="")
        s.model="local"
        return s

    def tool_history(self,size):
        s=self.session
        ctx=s.model_context
        msgs,start=ctx.begin(("api","openai","http://localhost/v1","local"),
            {"role":"system","content":"keep system"},[],
            {"role":"user","content":json.dumps(dict(request="initial",review_id=None))})
        ToolReply([{"id":"a","function":{"arguments":'{"action":"list"}'}}],
                  reasoning_content="private-trace",replay={"x":"private-replay"}).record(msgs,"raw-notes"+"a"*size)
        msgs.append(dict(role="assistant",content="retained output"))
        ctx.remember(msgs,start)
        s.history=[dict(role="user",content="keep this goal"),dict(role="assistant",content="retained output")]

    def test_compact_keeps_transcript_plan_and_resends_state(self):
        self.tool_history(103095)
        s=self.session
        ctx=s.model_context
        original=copy.deepcopy(s.history)
        s.review_id="review"
        ctx.committed_state=dict(last_run={"status":"completed"},current_steps=[1])
        ctx.observe_usage(100,800)
        with patch.object(provider,"completion",side_effect=AssertionError("no model request")):
            s.turn("/compact")
        self.assertEqual(s.history,original)
        self.assertEqual(s.review_id,"review")
        stats=ctx.details(s.history)
        self.assertLess(stats["chars"],200)
        self.assertGreater(stats["compaction"]["before"],103000)
        self.assertEqual(stats["latest_input"],900)
        self.assertFalse(stats["can_compact"])
        self.assertFalse(ctx.compact(s.history))
        state=dict(request="next",current_steps=[1],last_run={"status":"completed"},review_id=None)
        msgs,start=ctx.begin(ctx.identity,dict(role="system",content="system"),[],dict(role="user",content=json.dumps(state)))
        self.assertEqual(json.loads(msgs[-1]["content"]),state)
        self.assertEqual(start,len(msgs)-1)
        self.assertEqual(msgs[1:-1],original)
        self.assertNotIn("private-",str(msgs))
        self.assertNotIn("raw-notes",str(msgs))

    def test_desktop_threshold_uses_estimated_tokens_including_tools(self):
        self.tool_history(80000)
        ctx=self.session.model_context
        ctx.schema_bytes=1800
        stats=ctx.details(self.session.history)
        parts=stats["breakdown"]
        self.assertEqual(parts["definitions"],600)
        self.assertGreater(parts["results"],25000)
        self.assertGreater(parts["assistant"],0)
        self.assertGreater(parts["user"],0)
        self.assertGreater(parts["reminders"],0)
        self.assertEqual(stats["used_tokens"],sum(parts.values()))
        ctx.compact_at_tokens=stats["used_tokens"]+1
        self.assertFalse(ctx.compaction_due(self.session.history))
        ctx.compact_at_tokens-=1
        self.assertTrue(ctx.compaction_due(self.session.history))

    def test_desktop_local_preserves_recent_dialogue_without_using_model(self):
        self.tool_history(1300000)
        s=self.session
        s.history[-1]["content"]="观察值及限制 " * 1900
        s.model_context.compact_at_tokens=400000
        s.model_compaction=True
        original=copy.deepcopy(s.history)
        with patch.object(provider,"completion",side_effect=AssertionError("local only")):
            rec=s.compact_context(method="local")
        self.assertEqual(rec["method"],"local")
        self.assertTrue(s.model_compaction)
        self.assertEqual(s.model_context.turns[0][1],original)
        self.assertEqual(s.history,original)
        restored=ModelContext()
        restored.restore_compaction(s.history,rec)
        self.assertEqual(restored.turns,s.model_context.turns)

    def test_desktop_model_is_explicit_and_failure_does_not_trim(self):
        self.tool_history(80000)
        s=self.session
        s.model_compaction=False
        s.model_context.compact_at_tokens=400000
        s.history[-1]["content"]="Preserve these measurements. "*160
        before=copy.deepcopy(s.model_context.turns)
        with patch.object(provider,"completion",side_effect=RuntimeError("offline")):
            self.assertIsNone(s.compact_context(method="model"))
        self.assertEqual(s.model_context.turns,before)
        with patch.object(provider,"completion",return_value="Preserve measurements and the study design."):
            record=s.compact_context(method="model")
        self.assertEqual(record["method"],"model")
        self.assertFalse(s.model_compaction)
        self.assertEqual(s.model_context.turns[0][1][-2:],s.history)
        restored=ModelContext()
        restored.restore_compaction(s.history,record)
        self.assertEqual(restored.turns,s.model_context.turns)

    def test_desktop_large_window_trigger_and_recent_turns_after_reload(self):
        s=self.session
        ctx=s.model_context
        ctx.window_tokens=1000000
        ctx.compact_at_tokens=400000
        s.history=[{"role":"user" if i%2==0 else "assistant","content":f"measurement {i} "+"a"*10000}
                   for i in range(140)]
        ctx.turns=[(1100000,s.history[:110])]
        self.assertFalse(ctx.compaction_due(s.history))
        ctx.turns=[(1400000,s.history[:])]
        self.assertTrue(ctx.compaction_due(s.history))
        original=copy.deepcopy(s.history)
        record=s.auto_compact()
        self.assertGreater(record["tail_start"],0)
        self.assertEqual(ctx.turns[0][1][-12:],original[-12:])
        self.assertEqual(s.history,original)
        self.assertFalse(ctx.compaction_due(s.history))
        checkpoint.autosave(s)
        restored=self.fresh()
        checkpoint.switch(restored,self.root,s.session_id)
        self.assertEqual(restored.history,original)
        self.assertEqual(restored.model_context.turns,ctx.turns)

    def test_automatic_on_completed_turn(self):
        s=self.session
        ctx=s.model_context
        ctx.trim_at=40000
        answer=ToolReply([{"id":"final","function":{"arguments":'{"action":"reply","text":"Clear answer"}'}}],
                          reasoning_content="private-trace"+"x"*50000)
        with patch.object(provider,"completion",return_value=answer):
            s.turn("First question")
        self.assertTrue(ctx.compaction["automatic"])
        self.assertEqual(s.history[-1]["content"],"Clear answer")
        with patch.object(provider,"completion",return_value="Another answer") as call:
            s.turn("Next question")
        sent=call.call_args.args[1]
        self.assertIn("Clear answer",str(sent))
        self.assertNotIn("private-trace",str(sent))
        self.assertIn("current_steps",json.loads(sent[-1]["content"]))

    def test_restore_compaction_and_new_chat(self):
        s=self.session
        self.tool_history(100000)
        s.turn("/compact")
        key=s.session_id
        s.say("additional text")
        checkpoint.autosave(s)
        restored=self.fresh()
        restored.model_context.trim_at=80000
        checkpoint.switch(restored,self.root,key)
        self.assertEqual(restored.history,s.history)
        self.assertEqual(restored.model_context.compaction,s.model_context.compaction)
        with patch.object(provider,"completion",return_value="answer") as call:
            restored.turn("next")
        wire=str(call.call_args.args[1])
        self.assertIn("additional text",wire)
        self.assertIn("keep this goal",wire)
        self.assertNotIn("raw-notes",wire)
        checkpoint.switch(restored,self.root,"new")
        self.assertIsNone(restored.model_context.compaction)
        self.assertFalse(restored.model_context.turns)
        self.assertEqual(restored.model_context.trim_at,80000)

    def test_first_request_after_resume_keeps_every_post_compaction_exchange(self):
        self.tool_history(100000)
        s = self.session
        s.turn("/compact")
        for i in range(8):
            s.say(f"question {i}", "user")
            s.say(f"reply {i}")
        for desktop in (False, True):
            with self.subTest(desktop=desktop):
                # Continue autosaves to the resumed id. Restore the same
                # starting point for each frontend.
                checkpoint.autosave(s)
                restored = self.fresh()
                restored.desktop_activity = desktop
                restored.model_context.window_tokens = 64000
                checkpoint.switch(restored, self.root, s.session_id)
                with patch.object(provider, "completion", return_value="Done") as call:
                    restored.turn("Continue")
                messages = call.call_args.args[1]
                state = json.loads(messages[-1]["content"])
                self.assertEqual(state["request"], "Continue")
                self.assertEqual(state["recent_terminal_messages"], s.history[2:])
                self.assertNotIn("private-trace", str(messages))

    def test_history_without_cached_calls_and_long_dialogue(self):
        ctx=ModelContext()
        history=[dict(role="user" if i%2==0 else "assistant",content=f"part {i} "+"v"*3900+"keep end") for i in range(12)]
        self.assertTrue(ctx.details(history)["can_compact"])
        ctx.compact(history)
        self.assertLess(ctx.details(history)["chars"],12000)
        self.assertIn("part 0",str(ctx.turns))
        self.assertIn("part 11",str(ctx.turns))
        self.assertIn("keep end",str(ctx.turns))
        self.assertFalse(ctx.details(history)["can_compact"])

    def test_no_history_and_short_message(self):
        ctx=ModelContext()
        self.assertIsNone(ctx.compact([]))
        self.assertIsNone(ctx.compact([dict(role="user",content="hello")]))
        self.assertFalse(ctx.details([])["can_compact"])

    def test_model_summary_is_used_after_restart_and_never_includes_tool_payloads(self):
        s=self.session
        self.tool_history(103095)
        s.history[-1]["content"]="study notes "*400
        s.model_compaction=True
        summary="Keep the control group and verify the number of samples."
        with patch.object(provider,"completion",return_value=summary) as model:
            s.turn("/compact")
        self.assertNotIn("raw-notes",str(model.call_args.args))
        self.assertNotIn("private-",str(model.call_args.args))
        self.assertNotIn(summary,str(s.model_context.details(s.history)))
        self.assertNotIn(summary,str(s.history))
        self.assertEqual(s.model_context.compaction["summary"],summary)
        fresh=self.fresh()
        checkpoint.switch(fresh,self.root,s.session_id)
        with patch.object(provider,"completion",return_value="OK") as model:
            fresh.turn("Go on")
        messages=model.call_args.args[1]
        self.assertIn(summary,str(messages))
        self.assertNotIn("raw-notes",str(messages))
        self.assertEqual(messages[0]["role"],"system")
        self.assertIn("review_id",json.loads(messages[-1]["content"]))

    def test_model_failure_falls_back_locally(self):
        self.tool_history(60000)
        s=self.session
        s.model_compaction=True
        s.history[-1]["content"]="Long conversation. "*300
        with patch.object(provider,"completion",side_effect=RuntimeError("private-error")):
            s.turn("/compact")
        self.assertNotIn("summary",s.model_context.compaction)
        self.assertNotIn("private-error",str(s.model_context.turns))
        self.assertLess(s.model_context.history_chars(s.history),3000)

    def test_cancel_preserves_original_model_context(self):
        self.tool_history(53000)
        s=self.session
        s.history[-1]["content"]="Instructions "*500
        s.model_compaction=True
        original=copy.deepcopy(s.model_context.turns)
        def cancel(*args,**kwargs):
            s.cancel.set()
            raise InterruptedError
        with patch.object(provider,"completion",side_effect=cancel):
            s.turn("/compact")
        self.assertEqual(s.model_context.turns,original)
        self.assertIsNone(s.model_context.compaction)

    def test_automatic_model_summary_does_not_replace_live_turn(self):
        s=self.session
        s.model_context.trim_at=40000
        s.model_compaction=True
        answer=ToolReply([{"id":"final","function":{"arguments":json.dumps({"action":"reply","text":"answer "*100})}}],
                         reasoning_content="private-trace"+"x"*50000)
        summary="Preserve the original study controls."
        with patch.object(provider,"completion",side_effect=[answer,summary]) as model:
            s.turn("Please help")
        self.assertEqual(model.call_count,2)
        self.assertEqual(s.history[-1]["content"].strip(),("answer "*100).strip())
        self.assertEqual(s.model_context.compaction["summary"],summary)
        self.assertTrue(s.model_context.compaction["automatic"])
        self.assertNotIn("private-trace",str(model.call_args.args))

    def test_meter_uses_planner_after_resume_and_counts_summary_separately(self):
        from oggi.agents.agents import desktop_info
        from oggi.agents.llm import usage_log
        self.tool_history(101000)
        s=self.session
        s.history[-1]["content"]="Important report. "*120
        s.model_compaction=True
        with patch.object(provider,"completion",return_value="Keep the original controls and check the output."):
            s.turn("/compact")
        with usage_log.attempt("openai",s.model,{"session_id":s.session_id},None):
            usage_log.tokens(2400,123)
        fresh=self.fresh()
        checkpoint.switch(fresh,self.root,s.session_id)
        with patch.object(provider,"completion",side_effect=AssertionError("local estimate only")):
            stats=desktop_info.query(fresh,"context")
        self.assertEqual(stats["latest_input"],2400)
        self.assertNotIn("limit",stats)
        self.assertEqual(stats["compaction"]["method"],"model")
        for key in ["summary","system","tools","messages"]:
            self.assertGreater(stats["estimated"][key],0)
        self.assertEqual(fresh.model_context.prompt_bytes,0)
        self.assertNotIn("Keep the original",str(stats))
        fresh.model="other"
        other=desktop_info.query(fresh,"context")
        self.assertIsNone(other["latest_input"])
        self.assertNotEqual(other["meter_key"],stats["meter_key"])
        fresh.model=s.model
        fresh.api["base_url"]="http://localhost:3333/v1"
        self.assertNotEqual(desktop_info.query(fresh,"context")["meter_key"],stats["meter_key"])

    def test_local_compaction_preserves_prior_summary_and_next_model_input(self):
        s=self.session
        self.tool_history(90000)
        s.history[-1]["content"]="Prior observations "*120
        s.model_compaction=True
        summary="Remember the original goal and its controls."
        with patch.object(provider,"completion",return_value=summary):
            s.turn("/compact")
        s.model_compaction=False
        s.say("new experiment","user")
        s.say("new results "*650)
        with patch.object(provider,"completion",side_effect=AssertionError("local only")):
            s.turn("/compact")
        ctx=s.model_context
        self.assertEqual(ctx.compaction["method"],"local")
        self.assertEqual(ctx.compaction["summary_end"],2)
        self.assertIn(summary,str(ctx.turns))
        restored=self.fresh()
        checkpoint.switch(restored,self.root,s.session_id)
        self.assertEqual(restored.model_context.turns,ctx.turns)
        restored.say("third request","user")
        restored.say("third response "*400)
        restored.model_compaction=True
        with patch.object(provider,"completion",return_value="Updated report with all observations included.") as model:
            restored.turn("/compact")
        packet=json.loads(model.call_args.args[1][1]["content"])
        self.assertEqual(packet["previous_summary"],summary)
        self.assertIn("new experiment",str(packet["dialogue"]))
        self.assertIn("third response",str(packet["dialogue"]))

    def test_context_metadata_requires_explicit_window(self):
        from oggi.agents.llm.model_selection import model_windows
        rows=[{"id":"a","max_output_tokens":1024},{"id":"b","context_window":False},
              {"id":"c","context_length":65536},{"id":"d","max_model_len":128000},
              {"id":"e","context_window":-1},{"id":"f","context_window":1000000}]
        self.assertEqual(model_windows(rows),dict(c=65536,d=128000,f=1000000))

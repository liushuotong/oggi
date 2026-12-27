"""Provider-independent UI calls, desktop bridge isolation and session policy."""
from pathlib import Path
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

from oggi.agents.agents.conversation import Session
from oggi.agents.agents import planner
from oggi.agents.llm import actions,provider,codex_cli
from oggi.agents.llm.context import ToolReply
from oggi.agents.tools import computer_use as cu


class ComputerUseTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,dict(HOME=tmp.name,XDG_CONFIG_HOME=tmp.name,XDG_STATE_HOME=tmp.name),clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.root=Path(tmp.name).resolve()/"project"
        self.root.mkdir()
        self.events=[]
        self.session=Session(self.root, lambda k,p:self.events.append((k,p)), mode="api")
        self.session.desktop_activity=True
        self.session.api=dict(base_url="http://127.0.0.1",provider="openai",model="sample",api_key="")
        self.session.model="sample"
        self.conn=self.session.computer_use=Mock(enabled=True)
        self.conn.call.return_value=dict(snapshot="one",elements=[dict(ref="e1",name="Export")],text="page text")

    def test_same_action_from_named_legacy_and_json(self):
        obj={"op":"click","snapshot":"a","ref":"e42"}
        named=actions.decode_call(dict(name="computer_use",arguments=json.dumps(obj)), [cu.NAME])
        legacy=actions.decode_call(dict(name="next_action",arguments=json.dumps(dict(action=cu.NAME,**obj))),[cu.NAME])
        self.assertEqual(named,legacy)
        self.assertEqual(named,planner.parse_message(json.dumps(legacy),[cu.NAME]))
        self.assertEqual(actions.tool_functions([cu.NAME])[0]["function"]["parameters"],cu.SCHEMA["parameters"])
        self.assertIn("computer_use",json.dumps(codex_cli._schema(computer=True)))
        self.assertNotIn("computer_use",json.dumps(codex_cli._schema()))
        self.assertIn("snapshot",actions.function([cu.NAME])["function"]["parameters"]["properties"])

    def test_bad_requests_never_reach_the_host(self):
        for bad in (
          dict(op="run_code"), dict(op="requestPermission"), dict(op="click",ref="e1"),
          dict(op="open",url="javascript:alert(1)"),dict(op="open",url="https://u:p@example.test/"),
          dict(op="open",app="Example",url="https://example.test/"),
          dict(op="type",snapshot="x",ref="e1",text="password=sample-passcode"),
          dict(op="click",snapshot="s",x=1),dict(op="click",snapshot="s",x=True,y=2),
          dict(op="click",snapshot="s",ref="e1",x=1,y=1),
          dict(op="wait",seconds=float("nan")),dict(op="wait",seconds=31),
          dict(op="drag",snapshot="a",x=0,y=1),dict(op="upload",snapshot="s",file="/tmp"),
          dict(op="observe",local_text="not a host"),dict(op="observe",resume=True),
          dict(op="open",app="Finder",command="other"),
        ):
            with self.subTest(op=bad["op"]),self.assertRaises(ValueError):
                cu.validate(bad)
        self.conn.call.assert_not_called()

    def test_text_json_form_and_no_shell_when_scoped(self):
        def first(mode,messages,model,cancel,*,api):
            self.assertIn(cu.NAME,api["actions"])
            self.assertFalse(set(api["actions"]) & {"run_command","edit_file","plan","write_file","delegate"})
            return json.dumps({"action":cu.NAME,"op":"open","url":"https://example.test"})
        def second(mode,messages,model,cancel,*,api):
            self.assertIn("page text",messages[-1]["content"])
            return "Finished"
        seq=iter((first,second))
        with patch.object(provider,"completion",side_effect=lambda *a,**kw:next(seq)(*a,**kw)):
            self.session.turn("只用电脑操作打开页面，不运行命令")
        self.conn.call.assert_called_once()
        self.assertEqual(self.session.history[-1]["content"],"Finished")

    def test_manual_disabled_and_readonly_turns_do_not_expose_tool(self):
        def ask(*args,api):
            self.assertNotIn(cu.NAME,api["actions"])
            return "No actions"
        with patch.object(provider,"completion",side_effect=ask):
            self.session.turn("只设计方案，不要执行")
            self.session.turn("只用 computer_use，只设计方案")
            self.session.turn("computer use",allow_run=False)
            self.session.permission_policy.set_mode("read_only")
            self.session.turn("open a page")
            self.session.permission_policy.set_mode("open")
            self.conn.enabled=False
            self.session.turn("Open page")
        self.conn.call.assert_not_called()

    def test_screenshot_result_and_call_stay_paired_without_storing_pixels(self):
        self.conn.call.return_value=dict(snapshot="safe",text="Window text",png="PRIVATE_IMAGE_BYTES")
        reply=ToolReply([provider._call("ct",cu.NAME,{"op":"screenshot"})])
        def first(*a,**kw):return reply
        def second(mode,messages,model,cancel,*,api):
            self.assertEqual(api["computer_frame"],"PRIVATE_IMAGE_BYTES")
            self.assertEqual(messages[-1]["role"],"user")
            self.assertEqual(messages[-2]["tool_call_id"],"ct")
            self.assertIn("Window text",messages[-2]["content"])
            self.assertNotIn("PRIVATE_IMAGE_BYTES",str(messages))
            return "Verified"
        calls=iter((first,second))
        with patch.object(provider,"completion",side_effect=lambda *a,**kw:next(calls)(*a,**kw)):
            self.session.turn("Inspect the desktop")
        self.assertNotIn("PRIVATE_IMAGE_BYTES",str(self.events)+str(self.session.history)+str(self.session.trace))
        self.assertNotIn("PRIVATE_IMAGE_BYTES",str(self.session.model_context.turns))

    def test_nonvisual_model_requests_ocr_and_receives_no_bytes(self):
        self.session.model="deepseek-v4-pro"
        self.conn.call.return_value=dict(snapshot="a",png="NO_IMAGE",text="readable label")
        outputs=iter([ToolReply([provider._call("call",cu.NAME,{"op":"screenshot"})]),"done"])
        def ask(mode,messages,model,cancel,*,api):
            self.assertNotIn("NO_IMAGE",str(messages))
            self.assertNotIn("computer_frame",api)
            return next(outputs)
        with patch.object(provider,"completion",side_effect=ask):
            self.session.turn("Read the window")
        request=self.conn.call.call_args.args[0]
        self.assertTrue(request["ocr"])
        self.assertFalse(request["vision"])

    def test_multiple_calls_cannot_share_a_snapshot(self):
        pair=ToolReply([provider._call(str(i),cu.NAME,dict(op="click",snapshot="s",ref="e1")) for i in range(2)])
        with patch.object(provider,"completion",side_effect=[pair,"Stop"]):
            self.session.turn("Open my report")
        self.conn.call.assert_not_called()

    def test_upload_requires_individual_reference_and_file_scope_is_checked(self):
        external=self.root.parent/'other.csv'
        external.write_text('id\n123\n')
        def tool(**fields):
            return ToolReply([provider._call("call",cu.NAME,fields)])
        upload=tool(op="upload",ref="e4",snapshot="s",file=str(external))
        self.session.turn_references=((external.parent,True),)
        with patch.object(provider,"completion",side_effect=[upload,tool(op="open",url=external.as_uri()),"No action"]):
            self.session.turn("Attach file")
        self.conn.call.assert_not_called()
        self.session.turn_references=((external,False),)
        with patch.object(provider,"completion",side_effect=[upload,"OK"]):
            self.session.turn("Upload this file")
        self.conn.call.assert_called_once()

    def test_out_of_order_responses_and_cancellation(self):
        events=[]
        def emit(k,p):
            events.append((k,p))
            if k=="computer_request":
                transport.accept({"id":"stale","result":{"unexpected":True}})
                transport.accept({"id":p["id"],"result":{"ok":True}})
                transport.accept({"id":p["id"],"result":{"late":True}})
        transport=cu.DesktopConnection(emit)
        self.assertEqual(transport.call({"op":"status"},self.session,threading.Event()),{"ok":True})
        cancel=threading.Event()
        stalled=cu.DesktopConnection(lambda k,p:(events.append((k,p)),cancel.set()))
        with self.assertRaises(InterruptedError):
            stalled.call({"op":"observe"},self.session,cancel)
        self.assertEqual(events[-1][0],"computer_abort")
        self.assertEqual(events[-1][1]["id"],events[-2][1]["id"])

    def test_runtime_switch_off_after_request_prevents_dispatch(self):
        def ask(*a,**kw):
            self.session.permission_policy.set_options({"auto_execute":False})
            return ToolReply([provider._call("go",cu.NAME,dict(op="open",app="Calculator"))])
        responses=iter((ask,lambda *a,**kw:"Disabled"))
        with patch.object(provider,"completion",side_effect=lambda *a,**kw:next(responses)(*a,**kw)):
            self.session.turn("Open the calculator")
        self.conn.call.assert_not_called()

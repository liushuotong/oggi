import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from oggi.agents import tui_bridge
from oggi.agents.agents.conversation import Session
from oggi.agents.llm import desktop_profiles as dp, settings


class DesktopProfileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        env = patch.dict(os.environ, {"XDG_CONFIG_HOME": folder.name, "HOME": folder.name}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        auth = patch.object(dp.chatgpt_auth, "has_connection", return_value=True)
        auth.start()
        self.addCleanup(auth.stop)
        self.events = []
        self.emit = lambda event, data: self.events.append((event, data))
        self.session = Session(self.root, self.emit, mode="api")
        self.manager = dp.DesktopProfiles(self.session, self.emit)
        self.first = dict(id="", label="First", provider="openai", base_url="https://a.test/v1",
                          model="default-A", api_key="secret-A")

    def call(self, kind, **data):
        self.manager.handle("desktop_" + kind, data)
        self.assertEqual(self.events[-1][0], "provider_profiles")
        return self.events[-1][1]

    def test_independent_profiles_and_desktop_only_restore(self):
        legacy = settings.save("https://original.test", "legacy", "legacy-secret")
        a = self.call("save_profile", **self.first)["saved_id"]
        b = self.call("save_profile", **{**self.first, "base_url": "https://b.test",
                                        "label": "Second", "api_key": "secret-B"})["saved_id"]
        self.assertNotEqual(a, b)
        self.assertEqual(self.session.model, "")
        self.assertNotIn("secret-", json.dumps(self.events))
        self.assertNotIn("legacy-secret", json.dumps(self.events))
        response = self.call("switch_profile", id=a, model="alternate")
        self.assertEqual(response["active"], a)
        self.assertEqual(self.events[-2][0], "state_snapshot")
        self.assertEqual(self.session.api["api_key"], "secret-A")
        self.assertEqual(self.session.model, "alternate")
        fresh = Session(self.root, self.emit, mode="api")
        self.assertEqual(fresh.api, legacy)
        dp.DesktopProfiles(fresh, self.emit).restore()
        self.assertEqual(fresh.api, self.session.api)
        self.assertEqual(settings.load(), legacy)
        if os.name == "posix":
            self.assertEqual(dp._path().stat().st_mode & 0o077, 0)
        with self.assertRaises(dp.ProfileError):
            self.call("delete_profile", id=a)
        self.call("delete_profile", id=b)
        self.assertNotIn(b, dp._read()["items"])
        self.assertIn("legacy:openai", {p["id"] for p in response["items"] if not p["editable"]})

    def test_retain_key_only_same_provider_and_url(self):
        a = self.call("save_profile", **self.first)["saved_id"]
        edit = dict(self.first, id=a, api_key=None, label="Renamed")
        self.call("save_profile", **edit)
        self.assertEqual(dp._read()["items"][a]["api_key"], "secret-A")
        for change in ({"base_url": "https://b.test"}, {"provider": "anthropic"}, {"id": "legacy:openai"}):
            with self.assertRaises(dp.ProfileError):
                self.call("save_profile", **{**edit, **change})
        self.call("save_profile", **dict(edit, base_url="http://localhost:9000", api_key=""))
        self.assertEqual(dp._read()["items"][a]["api_key"], "")

    def test_desktop_excludes_codex_and_removes_connections(self):
        settings.write_private(dp._path(), dict(active="codex",model="old",items={}))
        self.assertNotIn("codex", {p["id"] for p in self.call("profiles")["items"]})
        with self.assertRaises(dp.ProfileError):
            self.call("switch_profile",id="codex")
        key=self.call("save_profile",**self.first,models=["alpha","beta"])["saved_id"]
        self.call("switch_profile",id=key)
        row=self.call("remove_model",id=key,model="beta")["items"][0]
        self.assertEqual(row["models"],["alpha"])
        self.call("delete_profile",id=key,confirmed=True)
        self.assertFalse(self.session.model)
        self.assertNotIn(key,dp._read()["items"])
        settings.save("https://source.test", "legacy", "legacy-secret")
        self.call("delete_profile",id="legacy:openai",confirmed=True)
        self.assertNotIn("legacy:openai",{x["id"] for x in self.call("profiles")["items"]})
        self.assertEqual(settings.load()["model"],"legacy")
        self.assertIn("legacy:openai",{x["id"] for x in self.call("restore_profiles")["items"]})

    def test_explicit_refresh_only_and_errors_have_no_secrets(self):
        with patch.object(dp.model_selection, "endpoint_models", return_value=["id1", "secret-A"]) as models:
            a = self.call("save_profile", **self.first)["saved_id"]
            self.call("switch_profile", id=a)
            models.assert_not_called()
            self.manager.discover(a)
            self.assertEqual(self.events[-1][1]["models"], ["id1"])
            models.side_effect = RuntimeError("secret-A")
            self.manager.discover(a)
            self.assertEqual(self.events[-2][0], "api_error")
            self.assertEqual(self.events[-1][1]["profile_id"], a)
            self.assertNotIn("secret-A", json.dumps(self.events))

    def test_bridge_protocol_and_invalid_request_recovery(self):
        commands = [("desktop_save_profile", self.first), ("desktop_switch_profile", {"id": "missing"}),
                    ("desktop_profiles", {}), ("shutdown", {})]
        stream = io.StringIO("".join(json.dumps({"command_type": name, "payload": body}) + "\n"
                                    for name, body in commands))
        output = io.StringIO()
        config = json.dumps({"workspace": str(self.root), "desktop": True})
        with patch.object(sys, "argv", ["bridge", "--startup-config", config]), \
                patch.object(sys, "stdin", stream), patch.object(sys, "stdout", output):
            tui_bridge.main()
        self.assertNotIn("secret-A", output.getvalue())
        self.assertEqual([json.loads(line)["event_type"] for line in output.getvalue().splitlines()],
                         ["provider_profiles", "api_error", "provider_profiles"])

    def test_per_chat_switch_keeps_history_and_default_connection(self):
        first=self.call("save_profile",**self.first)["saved_id"]
        second=self.call("save_profile",**{**self.first,"label":"Second","model":"modelB"})["saved_id"]
        self.call("switch_profile",id=first)
        sid=self.session.session_id
        self.session.history=[{"role":"user","content":"test"}]
        self.call("chat_profile",id=second,model="modelB",session=sid)
        self.assertEqual((self.session.session_id,self.session.model),(sid,"modelB"))
        self.assertEqual(self.session.history[0]["content"],"test")
        self.assertEqual(dp._read()["active"],first)
        self.session.session_id="next"
        self.manager.resume_chat()
        self.assertEqual(self.session.model,"default-A")
        self.session.session_id=sid
        self.manager.resume_chat()
        self.assertEqual(self.session.model,"modelB")

    def test_selected_models_get_same_prompt_without_switching(self):
        from oggi.agents.agents.desktop_workflow import panel_question
        a=self.call("save_profile",**self.first)["saved_id"]
        b=self.call("save_profile",**{**self.first,"label":"Two","model":"modelB"})["saved_id"]
        self.call("switch_profile",id=a)
        with patch("oggi.agents.llm.provider.completion",return_value="ok") as llm:
            panel_question(self.session,dict(message="shared",models=[dict(id=a),dict(id=b)]))
        self.assertEqual({c.args[2] for c in llm.call_args_list},{"default-A","modelB"})
        self.assertTrue(all(c.args[1][-1]["content"]=="shared" for c in llm.call_args_list))
        self.assertEqual(self.session.model,"default-A")
        self.assertNotIn("secret-A",str(self.session.history))

    def test_chat_effort_does_not_change_default(self):
        self.session.api={"provider":settings.DEEPSEEK}
        self.session.model="deepseek-flash"
        self.session.session_efforts[(self.session.session_id,self.session.effort_key())]="off"
        self.assertEqual(self.session.effort,"off")
        self.session.turn("/effort max")
        self.assertEqual(self.session.default_effort,"max")
        self.assertEqual(self.session.effort,"off")
        self.session.session_id="another"
        self.assertEqual(self.session.effort,"max")

    def test_fast_only_for_advertised_chatgpt_models(self):
        from oggi.agents.llm import chatgpt
        models=[dict(slug=k,visibility="list",**fields) for k,fields in
                [("alpha",{"additional_speed_tiers":["fast"]}),
                 ("beta",{"service_tiers":[{"id":"priority"}]}),("gamma",{})]]
        with patch.object(chatgpt,"_open",return_value=io.BytesIO(json.dumps({"models":models}).encode())):
            data=chatgpt.model_catalog()
        self.assertEqual([d["fast"] for d in data.values()],[True,True,False])

    def test_draft_discovery_and_multiple_models(self):
        with patch.object(dp.model_selection,"endpoint_models",return_value=["x","x","y","secret-A"]):
            self.manager.preview({**self.first,"model":"","request":"draft"})
        kind,data=self.events[-1]
        self.assertEqual(kind,"profile_preview")
        self.assertEqual(data["models"],["x","y"])
        self.assertFalse(dp._path().exists())
        row=self.call("save_profile",**self.first,models=["x","y","x"])
        self.assertEqual(row["items"][0]["models"],["x","y"])
        profile=row["saved_id"]
        self.manager.handle("desktop_profiles",{})
        self.assertEqual(self.events[-1][1]["items"][0]["models"],["x","y"])
        with patch.object(dp,"_models") as get:
            self.manager.preview({**self.first,"id":profile,"api_key":None,"base_url":"https://other.test/v1"})
            get.assert_not_called()
        self.assertNotIn("secret-A",json.dumps(self.events))

    def test_edit_active_connection_preserves_conversation(self):
        p=self.call("save_profile",**self.first)["saved_id"]
        self.session.history=[{"role":"user","content":"test"}]
        sid=self.session.session_id
        self.call("switch_profile",id=p)
        self.call("save_profile",**{**self.first,"id":p,"api_key":None,"model":"another"})
        self.assertEqual(self.session.model,"another")
        self.assertEqual(self.session.api["api_key"],"secret-A")
        self.assertEqual(self.session.session_id,sid)
        self.assertEqual(self.session.history[0]["content"],"test")
        with self.assertRaises(dp.ProfileError):
            self.call("save_profile",**self.first,models=["secret-A"])

    def test_model_discovery_error_codes_are_private(self):
        from urllib.error import HTTPError, URLError
        import ssl
        for provider in ("responses", "openai", "anthropic"):
            cfg = {**self.first, "provider":provider}
            for failure,reason in [(HTTPError("https://a.test/v1/models",403,"secret-A",{},io.BytesIO(b"secret-A")),"http"),
                                   (URLError(TimeoutError("secret-A")),"timeout"),
                                   (URLError(ssl.SSLError("secret-A")),"tls")]:
                with patch.object(dp.request,"build_opener") as opener:
                    opener.return_value.open.side_effect=failure
                    self.manager.preview({**cfg,"model":""})
                    event=self.events[-1][1]
                    self.assertEqual(event["reason"],reason)
                    self.assertEqual(event.get("status"),403 if reason=="http" else None)
                    req=opener.return_value.open.call_args.args[0]
                    self.assertEqual(req.get_header("User-agent"),"oggi")
                    self.assertEqual(req.full_url,"https://a.test/v1/models")
                    self.assertNotIn("secret-A",json.dumps(event))
                    opener.return_value.open.assert_called_once()

    def test_discovered_windows_persist_for_automatic_context_limits(self):
        def fake(profile, windows=None):
            if windows is not None:
                windows.update({"id1": 8192})
            return ["id1"]

        with patch.object(dp.model_selection, "endpoint_models", side_effect=fake):
            identifier = self.call("save_profile", **self.first, models=["id1"])["saved_id"]
            self.call("switch_profile", id=identifier)
            self.manager.discover(identifier)
        row = next(x for x in self.call("profiles")["items"] if x["id"] == identifier)
        self.assertEqual(row["windows"], {"id1": 8192})
        self.assertEqual(dp._read()["windows"][identifier], {"id1": 8192})

    def test_discovery_window_invalidated_when_endpoint_changes(self):
        identifier=self.call("save_profile", **self.first)["saved_id"]
        def discover(profile, windows=None):
            windows.update({"new-model":8192})
            return ["new-model"]
        with patch.object(dp.model_selection,"endpoint_models",side_effect=discover):
            self.manager.discover(identifier)
        self.assertEqual(dp._read()["windows"][identifier], {"new-model":8192})
        self.call("save_profile",**dict(self.first,id=identifier,base_url="https://new.test/v1",api_key="new-secret"))
        self.assertNotIn(identifier,dp._read().get("windows",{}))

    def test_stale_discovery_cannot_restore_previous_endpoint_windows(self):
        identifier=self.call("save_profile", **self.first)["saved_id"]
        def discover(profile, windows=None):
            self.call("save_profile",**dict(self.first,id=identifier,base_url="https://new.test/v1",api_key="new-secret"))
            windows.update({"stale":8192})
            return ["stale"]
        with patch.object(dp.model_selection,"endpoint_models",side_effect=discover):
            self.manager.discover(identifier)
        self.assertNotIn(identifier,dp._read().get("windows",{}))
        self.assertTrue(self.events[-1][1]["stale"])

    def test_chat_profile_switch_keeps_portable_compaction_summary(self):
        first=self.call("save_profile",**self.first)["saved_id"]
        second=self.call("save_profile",**dict(self.first,base_url="https://b.test/v1",api_key="secret-B"))["saved_id"]
        self.call("switch_profile",id=first)
        self.session.history=[{"role":"user" if n%2==0 else "assistant","content":"test "*800} for n in range(16)]
        context=self.session.model_context
        context.compact(self.session.history,summarize=lambda *_:"Keep the study constraints")
        context.turns.append((20,[{"role":"assistant","content":"previous","_replay":"provider replay"}]))
        self.call("switch_profile",id=second)
        self.assertEqual(context.compaction["summary"],"Keep the study constraints")
        self.assertNotIn("provider replay",json.dumps(context.turns))

    def test_discovery_skips_malformed_rows(self):
        with patch.object(dp.request,"build_opener") as opener:
            opener.return_value.open.return_value=io.BytesIO(b'{"data":[null,{},{"id":"demo","context_length":8192}]}')
            windows={}
            self.assertEqual(dp._models(self.first,windows),["demo"])
            self.assertEqual(windows,{"demo":8192})

    def test_local_api_protocols(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from oggi.agents.llm import provider
        calls=[]
        class Local(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self):
                calls.append((self.path,self.headers.get("Authorization"),self.headers.get("x-api-key")))
                self.respond({"data":[{"id":"local-test"}]})
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path,payload.get("model")))
                if self.path.endswith("/messages"):
                    self.respond({"content":[{"type":"text","text":"ok"}]})
                elif self.path.endswith("/responses"):
                    self.respond({"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":"ok"}]}]})
                else:
                    self.respond({"choices":[{"message":{"content":"ok"}}]})
            def respond(self,data):
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
        with HTTPServer(("127.0.0.1",0),Local) as local:
            thread=threading.Thread(target=local.serve_forever,daemon=True)
            thread.start()
            try:
                for wire,suffix in (("openai","chat/completions"),("anthropic","messages"),("responses","responses")):
                    url=f"http://127.0.0.1:{local.server_port}/v1/{suffix}"
                    cfg={**self.first,"base_url":url,"provider":wire}
                    self.manager.preview(cfg)
                    self.assertEqual(self.events[-1][1]["models"],["local-test"])
                    self.assertEqual(calls[-1],("/v1/models",None,"secret-A") if wire=="anthropic" else ("/v1/models","Bearer secret-A",None))
                    identifier=self.call("save_profile",**cfg)["saved_id"]
                    self.call("switch_profile",id=identifier)
                    result=provider.complete(self.session.api,self.session.model,[{"role":"system","content":"test"},{"role":"user","content":"ping"}])
                    self.assertEqual(result,"ok")
                    self.assertEqual(calls[-1],("/v1/"+suffix,"default-A"))
            finally:
                local.shutdown()
                thread.join()

    def test_default_model_is_per_provider_and_independent_of_chat(self):
        a=self.call("save_profile",**self.first)["saved_id"]
        b=self.call("save_profile",**{**self.first,"label":"Second","model":"B"})["saved_id"]
        self.call("switch_profile",id=a)
        self.call("default_model",id=b,model="B-2")
        self.assertEqual(self.session.model,"default-A")
        self.call("chat_profile",id=a,session=self.session.session_id,model="temporary")
        response=self.call("default_model",id=a,model="A-2")
        self.assertEqual(self.session.model,"temporary")
        item=next(x for x in response["items"] if x["id"]==a)
        self.assertEqual((item["model"],item["default_model"]),("temporary","A-2"))
        self.session.session_id="another"
        self.manager.resume_chat()
        self.assertEqual(self.session.model,"A-2")
        self.call("switch_profile",id=b)
        self.assertEqual(self.session.model,"B-2")
        self.call("switch_profile",id=a)
        restored=Session(self.root,self.emit,mode="api")
        dp.DesktopProfiles(restored,self.emit).restore()
        self.assertEqual(restored.model,"A-2")

    def test_chatgpt_default_not_replaced_by_temporary_model(self):
        self.call("switch_profile",id="chatgpt",model="main")
        self.call("chat_profile",id="chatgpt",model="temporary",session=self.session.session_id)
        self.call("default_model",id="chatgpt",model="second")
        self.assertEqual(self.session.model,"temporary")
        self.session.session_id="new-chat"
        self.manager.resume_chat()
        self.assertEqual(self.session.model,"second")
        self.call("switch_profile",id=self.call("save_profile",**self.first)["saved_id"])
        self.call("switch_profile",id="chatgpt")
        self.assertEqual(self.session.model,"second")

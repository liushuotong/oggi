import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import planner
from oggi.agents.llm import provider
from oggi.agents.llm.settings import DEEPSEEK
from oggi.agents.llm.deltas import split_suggestions


class ChatRecoveryTests(unittest.TestCase):
    def run_turn(self,results):
        choices=[]
        with TemporaryDirectory() as workspace, patch.object(provider,"completion",side_effect=results) as call:
            response=planner.converse("check",[],[],Path(workspace),"example",None,threading.Event(),
                                    api={"base_url":"http://localhost","suggest_next":choices.extend})
        return response,choices,call

    def test_reply_markdown_prefix_and_extra_suggestions(self):
        for value in ("[Paper](https://example.org) is relevant","[1] Evidence","\x60command\x60 is a code span",
                      "\x60\x60\x60python\nprint(1)\n\x60\x60\x60"):
            with self.subTest(value=value):
                (answer,decision),choices,call=self.run_turn([value+"\n\nnext_steps:\n- More\n- check"])
                self.assertEqual(answer,value)
                self.assertEqual(choices,["More"])
                self.assertIsNone(decision)
                call.assert_called_once()

    def test_split_only_terminal_suggestions(self):
        for text in ("Example\n\x60\x60\x60yaml\nnext_steps:\n- test\n\x60\x60\x60",
                     "Discussion\nnext_steps:\n- ok\nAppendix", "next_steps:\n- abc"):
            self.assertEqual(split_suggestions(text),(text,[]))
        self.assertEqual(split_suggestions('Answer\nnext_steps: ["A","B"]'),("Answer",["A","B"]))

    def test_recover_reply_only_and_safe_final_fallback(self):
        (answer,decision),choices,_=self.run_turn(['{"action":"reply","text":"answer\nline"}'])
        self.assertEqual((answer,decision),("answer\nline",None))
        (answer,decision),_,mock=self.run_turn(["{}","[]","[Source](https://example.org)"])
        self.assertIsNone(decision)
        self.assertEqual(answer,"[Source](https://example.org)")
        # The final recovery request must actually permit plain text.
        self.assertFalse(mock.call_args.kwargs["api"]["actions"])
        self.assertTrue(mock.call_args.args[1][0]["content"].startswith("You are the agent in oggi"))
        self.assertIn("Stop inspecting.", mock.call_args.args[1][-1]["content"])
        (answer,decision),_,_=self.run_turn(["{}","[]",'{"action":"approve","review_id":"1"}'])
        self.assertIsNone(decision)
        self.assertNotIn("approve",answer)

    def test_reply_only_repair_keeps_the_cached_prompt_prefix(self):
        copies=[]
        answers=["{}","[]","Final answer"]
        def fake(mode,messages,model,cancel,**kwargs):
            copies.append(json.loads(json.dumps(messages)))
            return answers[len(copies)-1]
        with TemporaryDirectory() as workspace, patch.object(provider,"completion",side_effect=fake):
            answer,decision=planner.converse("check",[],[],Path(workspace),"example",None,
                                             threading.Event(),api={"base_url":"http://localhost"})
        self.assertEqual((answer,decision),("Final answer",None))
        self.assertEqual(copies[2][:len(copies[1])],copies[1])
        self.assertTrue(copies[2][0]["content"].startswith("You are the agent in oggi"))
        self.assertIn("Stop inspecting.",copies[2][-1]["content"])

    def test_extra_action_not_salvaged_as_consent(self):
        with self.assertRaises(ValueError):
            planner.parse_message('{"action":"approve","review_id":"1"}\nnext_steps:\n- go',["reply","approve"])

    def test_deepseek_final_repair_sends_http_request_without_forced_tools(self):
        packets=[]
        answers=["{}", "[]", "Recovered Markdown"]
        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self,*_):
                pass
            def do_POST(self):
                packets.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                body=json.dumps({"choices":[{"message":{"content":answers[len(packets)-1]}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server=ThreadingHTTPServer(("127.0.0.1",0),Endpoint)
        worker=threading.Thread(target=server.serve_forever,daemon=True)
        worker.start()
        try:
            with TemporaryDirectory() as workspace:
                result=planner.converse("check",[],[],Path(workspace),"test",None,threading.Event(),
                    api={"base_url":f"http://127.0.0.1:{server.server_port}/v1","provider":DEEPSEEK,"api_key":""})
            self.assertEqual(result,("Recovered Markdown",None))
            self.assertEqual(len(packets),3)
            self.assertTrue(all("tool_choice" in p for p in packets[:2]))
            self.assertNotIn("tool_choice",packets[-1])
            self.assertNotIn("tools",packets[-1])
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

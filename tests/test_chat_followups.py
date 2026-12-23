import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oggi.agents.agents import planner
from oggi.agents.llm import provider


class ChatFollowups(unittest.TestCase):
    def test_same_turn_suggestions_no_extra_calls(self):
        result=[]
        api={"base_url":"https://example.invalid","provider":"openai","api_key":"",
             "suggest_next":result.extend}
        payload={"action":"reply","text":"**Values**","next_steps":["Sort the table","Compare columns"]}
        response={"choices":[{"message":{"content":json.dumps(payload)}}]}
        with TemporaryDirectory() as work, patch.object(provider,"_post_json",return_value=json.dumps(response)) as post:
            answer,decision=planner.converse("Compare", [{"role":"user","content":"Show the previous table"}],
                                             [],Path(work),"test",None,threading.Event(),api=api)
        self.assertEqual(answer,"**Values**")
        self.assertIsNone(decision)
        self.assertEqual(post.call_count,1)
        data=post.call_args.args[1]
        self.assertIn("next_steps",data["tools"][0]["function"]["parameters"]["properties"])
        self.assertIn("Show the previous table",str(data["messages"]))
        self.assertEqual(result,payload["next_steps"])

    def test_disabled_keeps_conversation_contract(self):
        response=json.dumps({"choices":[{"message":{"content":"hello"}}]})
        with TemporaryDirectory() as work,patch.object(provider,"_post_json",return_value=response) as post:
            planner.converse("test",[],[],Path(work),"test",None,threading.Event(),
                             api={"base_url":"https://example.invalid","api_key":""})
        self.assertNotIn("next_steps",str(post.call_args.args[1]))

    def test_filter_unusable_values(self):
        bad=["","/run","!something","https://example.org","password=abcdefghijk","a\nb",{},False,"same","x"*81]
        self.assertEqual(planner.clean_suggestions(bad+["A","A","B","C"],"same"),["A","B"])
        self.assertEqual(planner.clean_suggestions(None,"question"),[])

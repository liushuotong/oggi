import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

from oggi.agents.agents import planner
from oggi.agents.llm import provider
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
        self.assertFalse(mock.call_args.kwargs["api"]["actions"])
        (answer,decision),_,_=self.run_turn(["{}","[]",'{"action":"approve","review_id":"1"}'])
        self.assertIsNone(decision)
        self.assertNotIn("approve",answer)

    def test_extra_action_not_salvaged_as_consent(self):
        with self.assertRaises(ValueError):
            planner.parse_message('{"action":"approve","review_id":"1"}\nnext_steps:\n- go',["reply","approve"])

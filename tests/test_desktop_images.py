"""Clipboard screenshots are request parts, never stored conversation content."""
import base64
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from oggi.agents.llm import chatgpt, provider


class DesktopImageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, {"XDG_STATE_HOME": str(root)})
        env.start()
        self.addCleanup(env.stop)
        self.folder = root / "oggi" / "screenshots"
        self.folder.mkdir(parents=True)
        self.file = self.folder / ("a" * 32 + ".png")
        self.file.write_bytes((Path(__file__).resolve().parents[1] / "assets/oggi/oggi-16.png").read_bytes())
        self.b64 = base64.b64encode(self.file.read_bytes()).decode("ascii")
        self.url = "data:image/png;base64," + self.b64
        self.api = dict(base_url="https://example.invalid/v1", api_key="", provider="openai",
                        turn_images=[str(self.file)])
        self.messages = [{"role": "system", "content": "help"},
                         {"role": "user", "content": "earlier"},
                         {"role": "assistant", "content": "ok"},
                         {"role": "user", "content": "read screenshot"}]
        self.cancel = threading.Event()

    def request(self, mode="api", model="demo"):
        return provider.completion(mode, self.messages, model, self.cancel, api=self.api)

    def test_chat_image_retries_and_only_once_per_turn(self):
        self.api["retry_sleeper"] = lambda *_: False
        response = json.dumps({"choices": [{"message": {"content": "Done"}}]})
        with patch.object(provider, "_post_json", side_effect=[TimeoutError(), response, response]) as post:
            self.assertEqual(self.request(), "Done")
            self.assertNotIn("turn_images", self.api)
            self.assertEqual(self.request(), "Done")
        sent = [call.args[1]["messages"] for call in post.call_args_list]
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(sent[0][:-1], self.messages[:-1])
        self.assertEqual(sent[0][-1]["content"], [{"type": "text", "text": "read screenshot"},
                                                  {"type": "image_url", "image_url": {"url": self.url}}])
        self.assertEqual(sent[2], self.messages)
        self.assertEqual(self.messages[-1]["content"], "read screenshot")
        self.assertNotIn(str(self.file), str(sent))

    def test_responses_and_chatgpt(self):
        response = {"status": "completed", "output": [{"type": "message", "content": [
            {"type": "output_text", "text": "Done"}]}]}
        expected = [{"type": "input_text", "text": "read screenshot"},
                    {"type": "input_image", "image_url": self.url}]
        self.api.update(provider="responses", tools=[])
        with patch.object(provider, "_post_json", return_value=json.dumps(response)) as post:
            self.assertEqual(self.request(), "Done")
            self.assertEqual(post.call_args.args[1]["input"][-1]["content"], expected)
        self.api["turn_images"] = [str(self.file)]
        event = {"type": "response.completed", "response": response}
        stream = io.BytesIO(b"data: " + json.dumps(event).encode() + b"\n\n")
        with patch.object(chatgpt, "_open", return_value=stream) as post:
            self.assertEqual(self.request(mode="chatgpt"), "Done")
            self.assertEqual(post.call_args.args[1]["input"][-1]["content"], expected)
            self.assertNotIn("turn_images", self.api)
        self.assertNotIn(self.b64, str(self.messages))

    def test_anthropic(self):
        self.api.update(provider="anthropic")
        response = {"content": [{"type": "text", "text": "Done"}]}
        with patch.object(provider, "_post_json", return_value=json.dumps(response)) as post:
            self.assertEqual(self.request(), "Done")
            self.assertEqual(post.call_args.args[1]["messages"][-1]["content"][1], {
                "type": "image", "source": {"type": "base64", "media_type": "image/png", "data": self.b64}})

    def test_unsupported_models_never_fall_back_to_text_or_send_data(self):
        with patch.object(provider, "_post_json") as post:
            with self.assertRaisesRegex(RuntimeError, "不支持截图"):
                self.request(model="deepseek-v4-pro")
            with self.assertRaisesRegex(RuntimeError, "不支持截图"):
                self.request(mode="codex")
            post.assert_not_called()
        error = provider.ModelEndpointError("error", status=400, body="image_url not supported")
        with patch.object(provider, "_post_json", side_effect=error) as post:
            with self.assertRaisesRegex(RuntimeError, "拒绝了截图"):
                self.request()
            post.assert_called_once()

    def test_deepseek_flash_models_use_chat_completions_for_clipboard_and_window(self):
        response = json.dumps({"choices": [{"message": {"content": "Done"}}]})
        self.api.update(provider=provider.DEEPSEEK, base_url="https://api.deepseek.com", tools=[])
        self.assertFalse(provider.supports_computer_image("api", "deepseek-v4-pro", self.api))
        for i, name in enumerate(("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp")):
            self.assertTrue(provider.supports_computer_image("api", name, self.api))
            if i:
                self.api["computer_frame"] = self.b64
            with patch.object(provider, "_post_json", return_value=response) as post:
                self.assertEqual(self.request(model=name), "Done")
            url, payload = post.call_args.args
            self.assertEqual(url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(payload["model"], name)
            self.assertEqual(payload["thinking"], {"type": "enabled"})
            self.assertEqual(payload["messages"][-1]["content"][1],
                             {"type":"image_url", "image_url":{"url":self.url}})
            self.assertNotIn(self.b64, str(self.api))

    def test_computer_frame_only_in_next_successful_wire_request(self):
        self.api.pop("turn_images")
        self.api.update(computer_frame=self.b64, tools=[], retry_sleeper=lambda *_: False)
        self.messages[-1:-1] = [
            {"role":"assistant", "content":None, "tool_calls":[{"id":"capture", "type":"function",
              "function":{"name":"computer", "arguments":"{}"}}]},
            {"role":"tool", "tool_call_id":"capture", "content":"Window 1"}]
        original = json.dumps(self.messages)
        response = json.dumps({"status":"completed", "output":[{"type":"message",
                               "content":[{"type":"output_text", "text":"Done"}]}]})
        self.api["provider"] = "responses"
        with patch.object(provider, "_post_json", side_effect=[TimeoutError(),response,response]) as post:
            self.assertEqual(self.request(), "Done")
            self.assertEqual(self.request(), "Done")
        first, retry, later = [call.args[1]["input"] for call in post.call_args_list]
        self.assertEqual(first, retry)
        self.assertEqual(first[-2], {"type":"function_call_output","call_id":"capture","output":"Window 1"})
        self.assertEqual(first[-1]["content"][1], {"type":"input_image","image_url":self.url})
        self.assertNotIn(self.b64, str(later))
        self.assertNotIn(self.b64, str(self.api))
        self.assertEqual(json.dumps(self.messages), original)

    def test_computer_frame_rejection_falls_back_once_without_exposing_payload(self):
        self.api.pop("turn_images")
        response = json.dumps({"choices":[{"message":{"content":"Done"}}]})
        for status in (400, 415, 422):
            notices = []
            self.api.update(computer_frame=self.b64, capabilities={}, computer_image_notice=notices.append)
            error = provider.ModelEndpointError("rejected", status=status, body="echo "+self.b64)
            with patch.object(provider, "_post_json", side_effect=[error, response]) as post:
                self.assertEqual(self.request(), "Done")
            sent, retried = [call.args[1]["messages"] for call in post.call_args_list]
            self.assertIn(self.b64, str(sent))
            self.assertNotIn(self.b64, str(retried))
            self.assertIn("No Computer Use screenshot", retried[-1]["content"])
            self.assertFalse(provider.supports_computer_image("api","demo",self.api))
            self.assertNotIn("computer_frame", self.api)
            self.assertEqual(len(notices), 1)
            self.assertIn(str(status), notices[0])
            self.assertNotIn(self.b64, notices[0])
            self.assertEqual(self.messages[-1]["content"], "read screenshot")

    def test_chatgpt_http_rejection_uses_text_without_changing_provider(self):
        self.api.pop("turn_images")
        self.api["computer_frame"] = self.b64
        event = {"type":"response.completed","response":{"status":"completed",
                 "output":[{"type":"message","content":[{"type":"output_text","text":"Done"}]}]}}
        stream = io.BytesIO(b"data: "+json.dumps(event).encode()+b"\n\n")
        with patch.object(chatgpt, "_open", side_effect=[ValueError("ChatGPT returned HTTP 422."),stream]) as post:
            self.assertEqual(self.request(mode="chatgpt"), "Done")
        self.assertEqual(post.call_count, 2)
        self.assertIn(self.b64, str(post.call_args_list[0].args))
        self.assertNotIn(self.b64, str(post.call_args_list[1].args))

    def test_no_computer_frame_for_nonvisual_subagents_or_invalid_images(self):
        self.api.pop("turn_images")
        for mode,model,extra in (("api","deepseek-v4-pro",{}), ("codex","demo",{}),
                                ("api","demo",{"capabilities":{"computer_image":False}}),
                                ("api","demo",{"purpose":"subagent"}), ("api","demo",{"computer_frame":"junk"})):
            self.api = dict(provider="openai",computer_frame=self.b64)
            self.api.update(extra)
            with patch.object(provider, "_completion", return_value="Done") as send:
                self.assertEqual(self.request(mode, model), "Done")
                send.assert_called_once()
            self.assertNotIn(self.b64, str(send.call_args))
            self.assertNotIn("computer_frame", self.api)

    def test_no_computer_fallback_for_auth_or_cancel_and_no_permanent_false_negative(self):
        self.api.pop("turn_images")
        self.api.update(computer_frame=self.b64)
        denied = provider.ModelEndpointError("unauthorized", status=401)
        with patch.object(provider, "_post_json", side_effect=denied) as send:
            with self.assertRaises(provider.ModelEndpointError):
                self.request()
            send.assert_called_once()
        self.api.update(computer_frame=self.b64)
        invalid = provider.ModelEndpointError("bad request", status=400)
        with patch.object(provider, "_post_json", side_effect=[invalid,invalid]) as send:
            with self.assertRaises(provider.ModelEndpointError):
                self.request()
            self.assertEqual(send.call_count, 2)
        self.assertTrue(provider.supports_computer_image("api", "demo", self.api))
        def abort(*args, **kwargs):
            self.cancel.set()
            raise invalid
        self.api.update(computer_frame=self.b64)
        with patch.object(provider, "_post_json", side_effect=abort) as send:
            with self.assertRaises(InterruptedError):
                self.request()
            send.assert_called_once()

    def test_reject_invalid_or_oversized_files_before_request(self):
        outside = self.folder.parent / self.file.name
        outside.write_bytes(self.file.read_bytes())
        rejected = [[str(outside)], [str(self.file)] * 9, [str(self.folder / "missing.png")]]
        if os.name != "nt":
            symlink = self.folder / ("b" * 32 + ".png")
            symlink.symlink_to(outside)
            rejected.append([str(symlink)])
        with patch.object(provider, "_post_json") as post:
            for paths in rejected:
                self.api["turn_images"] = paths
                with self.subTest(paths=paths), self.assertRaises(RuntimeError):
                    self.request()
            self.api["turn_images"] = [str(self.file)]
            self.file.write_bytes(b"\x89PNG\r\n\x1a\nnot a valid image")
            with self.assertRaisesRegex(RuntimeError, "格式无效"):
                self.request()
            with self.file.open("wb") as stream:
                stream.truncate(20 * 1024 * 1024 + 1)
            with self.assertRaisesRegex(RuntimeError, "20 MiB"):
                self.request()
            post.assert_not_called()

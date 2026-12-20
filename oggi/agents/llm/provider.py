"""Model transports and native tool-call replay for oggi agents."""
import json
import os
import queue
from pathlib import Path
import subprocess
import sys
import time
import threading
from typing import Any
from urllib.parse import urlsplit

from . import actions
from .context import ToolReply
from .deltas import AnswerStream
from .settings import DEEPSEEK, DEEPSEEK_DEFAULT_EFFORT


class ToolsUnsupported(RuntimeError):
    """The endpoint explicitly declined function calling for this model."""


MODES = ("api", "chatgpt", "codex")

def default_mode():
    if os.environ.get("OGGI_AGENT_PROVIDER"):
        return os.environ["OGGI_AGENT_PROVIDER"]
    from .settings import config_path
    if (config_path().exists() or config_path().with_name("api-active.json").exists()
            or os.environ.get("OPENAI_COMPATIBLE_BASE_URL") or os.environ.get("OPENAI_COMPATIBLE_MODEL")
            or os.environ.get("ANTHROPIC_MODEL")):
        return "api"
    if os.name == "posix":
        from .chatgpt_auth import has_connection
        try:
            connected = has_connection()
        except (OSError, ValueError):
            # Keep offline commands usable. Access to this provider will explain the store error.
            connected = True
        if connected:
            return "chatgpt"
    return "api"


def completion(mode, messages, model, cancel, *, api=None):
    if mode == "codex":
        from . import codex_cli
        return codex_cli.completion(messages, model, cancel)
    if mode == "chatgpt":
        from . import chatgpt
        options = {}
        if api and api.get("answer_delta"):
            options["output_delta"] = AnswerStream(api["answer_delta"], api.get("actions", ())).feed
        return chatgpt.completion(messages, model, cancel, **options, effort=(api or {}).get("effort", "default"),
                                  observe_usage=(api or {}).get("observe_usage"),
                                  cache_key=(api or {}).get("cache_key"))
    if mode != "api":
        raise ValueError(f"Unavailable provider: {mode}")
    if api is None:
        from .settings import load
        api = load()
    if not model or (not api["base_url"] and not api.get("provider", "").startswith("pi:")):
        raise ValueError("Open /api to set your endpoint and model, or /login for ChatGPT. /workflow and /add work offline.")
    return complete({**api, "cancel": cancel}, model, messages)



def _post_json(endpoint: str, payload: dict[str, Any], *, api_key: str, timeout_seconds: int = 120, cancel=None, anthropic=False, activity=None, output_delta=None) -> str:
    # urllib can block in DNS, TLS, response headers or a body read. Owning the
    # request in a short-lived child lets us abort any of those stages while
    # preserving urllib's existing proxy and certificate behavior.
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Cancelled")
    worker = Path(__file__).with_name("http_worker.py").resolve()
    body = json.dumps({"endpoint": endpoint, "payload": payload, "api_key": api_key,
                       "timeout": timeout_seconds, "anthropic": anthropic, "deltas": bool(output_delta)}).encode()
    deadline = time.monotonic() + timeout_seconds
    with subprocess.Popen([sys.executable, "-I", "-S", str(worker)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        incoming = queue.Queue()

        def exchange():
            try:
                with proc.stdin:
                    proc.stdin.write(body)
                for line in proc.stdout:
                    incoming.put(json.loads(line))
            except (OSError, ValueError):
                pass
            finally:
                incoming.put(None)

        reader = threading.Thread(target=exchange, daemon=True)
        reader.start()
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for the model endpoint.")
                try:
                    envelope = incoming.get(timeout=min(.05, remaining))
                except queue.Empty:
                    continue
                if envelope is None:
                    raise RuntimeError("Model HTTP request worker exited unexpectedly.")
                if "fragment" in envelope and output_delta:
                    output_delta(envelope["fragment"])
                    continue
                if "activity" not in envelope:
                    break
                if activity:
                    activity(envelope["activity"])
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            reader.join()
        if envelope.get("tools_unsupported"):
            raise ToolsUnsupported("This model does not accept native tools.")
        if "error" in envelope:
            raise RuntimeError(envelope["error"])
        return envelope["response"]


def _tool_reply(calls, *, reasoning=None, content=None, replay=None):
    ids = set()
    for call in calls:
        if call["function"]["name"] != "next_action":
            raise ValueError("Unexpected tool name.")
        call_id = call.get("id")
        if not isinstance(call_id, str) or not call_id or call_id in ids:
            raise ValueError("Expected unique tool call IDs.")
        ids.add(call_id)
    return ToolReply(calls, reasoning, content, replay)


def _call(call_id, name, arguments):
    return {"id": call_id, "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}


def _anthropic_history(messages):
    history = []
    for msg in messages:
        if msg["role"] == "tool":
            block = {"type": "tool_result", "tool_use_id": msg["tool_call_id"], "content": msg["content"]}
            if history and history[-1]["role"] == "user" and isinstance(history[-1]["content"], list):
                history[-1]["content"].append(block)
            else:
                history.append({"role": "user", "content": [block]})
        else:
            history.append({"role": msg["role"], "content": msg.get("_replay", msg["content"])})
    return history


def _text_history(messages):
    history = []
    for msg in messages:
        if msg.get("tool_calls"):
            arguments = [call["function"]["arguments"] for call in msg["tool_calls"]]
            history.append({"role": "assistant", "content": "\n".join(arguments)})
        elif msg["role"] == "tool":
            history.append({"role": "user", "content": "Tool observation:\n" + msg["content"]})
        else:
            history.append({"role": msg["role"], "content": msg["content"]})
    return history


def _anthropic(api, model, messages, fn, report):
    base = api["base_url"].rstrip("/")
    payload = {"model": model, "system": messages[0]["content"], "max_tokens": 4096,
               "messages": _anthropic_history(messages[1:])}
    if api.get("effort") not in (None, "default", "off"):
        payload["output_config"] = {"effort": api["effort"]}
    if fn:
        payload["tools"] = [{"name": fn["name"], "description": fn["description"], "input_schema": fn["parameters"]}]
        if urlsplit(base).hostname == "api.anthropic.com":
            payload["cache_control"] = {"type": "ephemeral"}
    response = json.loads(_post_json(base + "/messages", payload, api_key=api["api_key"],
                                     timeout_seconds=90, anthropic=True, cancel=api.get("cancel")))
    usage = response.get("usage") or {}
    hit, fresh = usage.get("cache_read_input_tokens"), usage.get("input_tokens")
    if report:
        report(hit, fresh + (usage.get("cache_creation_input_tokens") or 0) if isinstance(fresh, int) else None)
    blocks = response["content"]
    if activity := api.get("model_activity"):
        for block in blocks:
            if block.get("type") == "thinking" and block.get("thinking"):
                activity(block["thinking"])
    calls = [_call(b["id"], b["name"], b["input"]) for b in blocks if b["type"] == "tool_use"]
    if calls:
        return _tool_reply(calls, replay=blocks)
    return unwrap_json("".join(b["text"] for b in blocks if b["type"] == "text"))


def _pi(api, model, messages, fn, report):
    from .pi import request
    result = request({"action": "complete", "provider": api["provider"][3:], "model": model,
                      "key": api["api_key"], "effort": api.get("effort"), "messages": messages, "tools": [fn] if fn else []}, 90, cancel=api.get("cancel"))
    if result.get("toolsUnsupported"):
        raise ToolsUnsupported("This model does not accept native tools.")
    if activity := api.get("model_activity"):
        for note in result.get("activity", []):
            activity(note)
    usage = result.get("usage") or {}
    if report:
        fresh = usage.get("input")
        report(usage.get("cacheRead"),
               fresh + (usage.get("cacheWrite") or 0) if isinstance(fresh, int) else None)
    if replay := result.get("assistant"):
        blocks = [b for b in replay["content"] if b["type"] == "toolCall"]
        if any(b.get("argumentsError") for b in blocks):
            raise ValueError("Incomplete tool arguments.")
        return _tool_reply([_call(b["id"], b["name"], b["arguments"]) for b in blocks], replay=replay)
    return unwrap_json(result["text"])


def _chat(api, model, messages, fn, report):
    payload = {"model": model, "messages": [m.get("_replay", m) for m in messages], "stream": False}
    effort = api.get("effort")
    if api.get("provider") == DEEPSEEK:
        if effort in (None, "default"):
            effort = DEEPSEEK_DEFAULT_EFFORT
        payload["thinking"] = {"type": "disabled" if effort == "off" else "enabled"}
    if effort not in (None, "default", "off"):
        payload["reasoning_effort"] = effort
    if fn:
        payload["tools"] = [{"type": "function", "function": fn}]
        if api.get("provider") == DEEPSEEK:
            payload["tool_choice"] = {"type": "function", "function": {"name": fn["name"]}}
    activity = api.get("model_activity")
    options = {}
    received_activity = False

    def on_activity(note):
        nonlocal received_activity
        received_activity = True
        activity(note)

    if api.get("answer_delta"):
        payload["stream"] = True
        options["output_delta"] = AnswerStream(api["answer_delta"], api.get("actions", ())).feed
    if activity and api.get("provider") == DEEPSEEK:
        payload.update(stream=True, stream_options={"include_usage": True})
        options["activity"] = on_activity
    raw = _post_json(api["base_url"].rstrip("/") + "/chat/completions", payload, api_key=api["api_key"], timeout_seconds=90, cancel=api.get("cancel"), **options)
    response = json.loads(raw)
    usage = response.get("usage") or {}
    if report:
        hit = usage.get("prompt_cache_hit_tokens")
        miss = usage.get("prompt_cache_miss_tokens")
        if hit is None:
            hit = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            total = usage.get("prompt_tokens")
            miss = total - hit if isinstance(total, int) and isinstance(hit, int) else None
        report(hit, miss)
    message = response["choices"][0]["message"]
    if activity and not received_activity and message.get("reasoning_content"):
        activity(message["reasoning_content"])
    if message.get("tool_calls"):
        replay = None
        if "reasoning_details" in message:
            replay = {"role": "assistant", **{k: message[k] for k in
                      ("content", "tool_calls", "reasoning_content", "reasoning_details") if k in message}}
        return _tool_reply(message["tool_calls"], reasoning=message.get("reasoning_content"),
                           content=message.get("content"), replay=replay)
    return unwrap_json(message["content"])


def complete(api, model, messages):
    name = api.get("provider", "openai")
    transport = _anthropic if name == "anthropic" else _chat
    if name.startswith("pi:") and name != DEEPSEEK:
        transport = _pi
    capabilities = api.setdefault("capabilities", {})
    fn = actions.function(api["actions"])["function"] if api.get("actions") else None
    report = api.get("observe_usage")
    if fn and capabilities.get("tools", True):
        try:
            return transport(api, model, messages, fn, report)
        except ToolsUnsupported:
            capabilities["tools"] = False
    return transport(api, model, _text_history(messages), None, report)


def unwrap_json(text):
    text = text.strip()
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return text

"""Model transports and native tool-call replay for oggi agents."""
import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import urlsplit

from . import actions
from .context import ToolReply
from .settings import DEEPSEEK


class ToolsUnsupported(RuntimeError):
    """The endpoint explicitly declined function calling for this model."""


class _DirectEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # An authenticated prompt belongs to the configured endpoint.
        return None


def _post_json(endpoint: str, payload: dict[str, Any], *, api_key: str, timeout_seconds: int = 120, anthropic=False) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if anthropic:
        headers["anthropic-version"] = "2023-06-01"
        if api_key:
            headers["x-api-key"] = api_key
    elif api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    http_request = urllib.request.Request(
        endpoint,
        data=body,
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.build_opener(_DirectEndpoint).open(http_request, timeout=timeout_seconds) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code in {400, 404, 422} and "tools" in payload:
            detail = exc.read(16_384).decode("utf-8", errors="replace").lower()
            if (re.search(r"\btools?\b|function.calling", detail)
                    and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                raise ToolsUnsupported("This model does not accept native tools.") from exc
        raise RuntimeError(f"model endpoint returned HTTP {exc.code} ({exc.reason})") from exc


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
                                     timeout_seconds=90, anthropic=True))
    usage = response.get("usage") or {}
    hit, fresh = usage.get("cache_read_input_tokens"), usage.get("input_tokens")
    if report:
        report(hit, fresh + (usage.get("cache_creation_input_tokens") or 0) if isinstance(fresh, int) else None)
    blocks = response["content"]
    calls = [_call(b["id"], b["name"], b["input"]) for b in blocks if b["type"] == "tool_use"]
    if calls:
        return _tool_reply(calls, replay=blocks)
    return unwrap_json("".join(b["text"] for b in blocks if b["type"] == "text"))


def _pi(api, model, messages, fn, report):
    from .pi import request
    result = request({"action": "complete", "provider": api["provider"][3:], "model": model,
                      "key": api["api_key"], "effort": api.get("effort"), "messages": messages, "tools": [fn] if fn else []}, 90)
    if result.get("toolsUnsupported"):
        raise ToolsUnsupported("This model does not accept native tools.")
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
    if api.get("provider") != DEEPSEEK and api.get("effort") not in (None, "default", "off"):
        payload["reasoning_effort"] = api["effort"]
    if fn:
        payload["tools"] = [{"type": "function", "function": fn}]
        if api.get("provider") == DEEPSEEK:
            effort = api.get("effort", "off")
            if effort != "off":
                payload["reasoning_effort"] = effort
            payload.update(thinking={"type": "disabled" if effort == "off" else "enabled"},
                           tool_choice={"type": "function", "function": {"name": fn["name"]}})
    raw = _post_json(api["base_url"].rstrip("/") + "/chat/completions", payload, api_key=api["api_key"], timeout_seconds=90)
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

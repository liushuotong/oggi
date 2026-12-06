"""HTTP transport for OpenAI-compatible and Anthropic model endpoints."""
import json
import urllib.error
import urllib.request
from typing import Any

from . import actions
from .context import ToolReply
from .settings import DEEPSEEK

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
        raise RuntimeError(f"model endpoint returned HTTP {exc.code} ({exc.reason})") from exc

def complete(api, model, messages):
    base = api["base_url"].rstrip("/")
    if api.get("provider") != DEEPSEEK and api.get("provider", "").startswith("pi:"):
        from .pi import request
        result = request({"action": "complete", "provider": api["provider"][3:], "model": model,
                        "key": api["api_key"], "messages": messages}, 90)
        usage = result["usage"]
        if report := api.get("observe_usage"):
            if usage.get("cacheRead") is not None and usage.get("input") is not None:
                report(usage["cacheRead"], usage["input"] + (usage.get("cacheWrite") or 0))
        return unwrap_json(result["text"])
    if api.get("provider") == "anthropic":
        payload = {"model": model, "system": messages[0]["content"],
                   "messages": messages[1:], "max_tokens": 4096}
        raw = _post_json(base + "/messages", payload, api_key=api["api_key"],
                         timeout_seconds=90, anthropic=True)
        response = json.loads(raw)
        usage = response.get("usage") or {}
        if (report := api.get("observe_usage")) and "cache_read_input_tokens" in usage and "input_tokens" in usage:
            report(usage["cache_read_input_tokens"], usage["input_tokens"] + (usage.get("cache_creation_input_tokens") or 0))
        blocks = response["content"]
        text = "".join(b["text"] for b in blocks if b["type"] == "text").strip()
        return unwrap_json(text)
    payload = {"model": model, "messages": messages, "stream": False,
               "response_format": {"type": "json_object"}}
    native = api.get("provider") == DEEPSEEK and api.get("actions")
    if native:
        tool = actions.function(native)
        payload.pop("response_format")
        effort = api.get("effort", "off")
        if effort != "off":
            payload["reasoning_effort"] = effort
        payload.update(tools=[tool], thinking={"type": "disabled" if effort == "off" else "enabled"},
                       tool_choice={"type": "function", "function": {"name": "next_action"}})
    raw = _post_json(base + "/chat/completions", payload, api_key=api["api_key"], timeout_seconds=90)
    response = json.loads(raw)
    usage = response.get("usage") or {}
    if report := api.get("observe_usage"):
        if "prompt_cache_hit_tokens" in usage:
            report(usage["prompt_cache_hit_tokens"], usage.get("prompt_cache_miss_tokens"))
        else:
            cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            total = usage.get("prompt_tokens")
            if isinstance(cached, int) and isinstance(total, int):
                report(cached, total - cached)
    message = response["choices"][0]["message"]
    if native and message.get("tool_calls"):
        calls = message["tool_calls"]
        if len(calls) != 1 or calls[0]["function"]["name"] != "next_action":
            raise ValueError("Expected one next_action call.")
        if not isinstance(calls[0].get("id"), str) or not calls[0]["id"]:
            raise ValueError("Missing tool call ID.")
        return ToolReply(calls[0], message.get("reasoning_content"))
    return message["content"]


def unwrap_json(text):
    text = text.strip()
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return text

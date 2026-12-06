"""Route OGGI planner requests to the selected account or API profile."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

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
        return chatgpt.completion(messages, model, cancel)
    if mode != "api":
        raise ValueError(f"Unavailable provider: {mode}")
    if api is None:
        from .settings import load
        api = load()
    if not model or (not api["base_url"] and not api.get("provider", "").startswith("pi:")):
        raise ValueError("Open /api to set your endpoint and model, or /login for ChatGPT. /workflow and /add work offline.")
    return complete(api, model, messages, cancel=cancel)


def complete(api, model, messages, cancel=None):
    base = api["base_url"].rstrip("/")
    if api.get("provider", "").startswith("pi:"):
        from .pi import request
        text = request({"action": "complete", "provider": api["provider"][3:], "model": model,
                        "key": api["api_key"], "messages": messages}, 90, cancel=cancel)
        return unwrap_json(text)
    if api.get("provider") == "anthropic":
        payload = {"model": model, "system": messages[0]["content"],
                   "messages": messages[1:], "max_tokens": 4096}
        raw = _post_json(base + "/messages", payload, api_key=api["api_key"],
                         timeout_seconds=90, anthropic=True, cancel=cancel)
        blocks = json.loads(raw)["content"]
        text = "".join(b["text"] for b in blocks if b["type"] == "text").strip()
        return unwrap_json(text)
    payload = {"model": model, "messages": messages, "stream": False,
               "response_format": {"type": "json_object"}}
    raw = _post_json(base + "/chat/completions", payload, api_key=api["api_key"], timeout_seconds=90, cancel=cancel)
    return json.loads(raw)["choices"][0]["message"]["content"]


def unwrap_json(text):
    text = text.strip()
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return text


def _post_json(endpoint: str, payload: dict[str, Any], *, api_key: str, timeout_seconds: int = 120, cancel=None, anthropic=False) -> str:
    # urllib can block in DNS, TLS, response headers or a body read. Owning the
    # request in a short-lived child lets us abort any of those stages while
    # preserving urllib's existing proxy and certificate behavior.
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Cancelled")
    worker = Path(__file__).with_name("http_worker.py").resolve()
    body = json.dumps({"endpoint": endpoint, "payload": payload, "api_key": api_key,
                       "timeout": timeout_seconds, "anthropic": anthropic}).encode()
    deadline = time.monotonic() + timeout_seconds
    with subprocess.Popen([sys.executable, "-I", "-S", str(worker)], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("Timed out waiting for the model endpoint.")
                try:
                    raw, _ = proc.communicate(body, timeout=min(.05, remaining))
                    break
                except subprocess.TimeoutExpired:
                    body = None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Cancelled")
        if proc.returncode:
            raise RuntimeError("Model HTTP request worker exited unexpectedly.")
        envelope = json.loads(raw)
        if "error" in envelope:
            raise RuntimeError(envelope["error"])
        return envelope["response"]

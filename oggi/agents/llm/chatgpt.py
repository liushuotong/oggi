"""ChatGPT plan inference through OpenAI's supported public Responses API."""
import json
import re
from urllib import error

from . import chatgpt_auth as auth


def _open(path, body=None):
    headers = {"Authorization": "Bearer " + auth.credential()}
    if body is not None:
        headers.update({"Content-Type":"application/json", "Accept":"text/event-stream"})
    try:
        return auth.open_request(auth.RESOURCE + path, headers=headers,
                                 body=json.dumps(body).encode() if body is not None else None, timeout=90)
    except error.HTTPError as exc:
        with exc:
            hint = {401:"Use /login again.", 403:"Check the model, account permissions and plan sharing.",
                    429:"Review your plan limits at " + auth.USAGE}.get(exc.code, "Try again later.")
            raise ValueError(f"ChatGPT returned HTTP {exc.code}. {hint} No API fallback.") from None
    except (error.URLError, OSError) as exc:
        raise ValueError("Could not reach the ChatGPT model service. No API fallback.") from exc


def model_catalog():
    """Return visible models in account order with their Responses API options."""
    with _open("/models") as response:
        data = json.load(response)
    choices = {}
    for entry in data.get("models", []):
        if not isinstance(entry, dict) or entry.get("visibility") != "list":
            continue
        slug = entry.get("slug")
        if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9._:-]+", slug):
            continue
        # The catalog can also include orchestration modes specific to other clients.
        levels = ["default"]
        for option in entry.get("supported_reasoning_levels") or []:
            level = option.get("effort") if isinstance(option, dict) else option
            if level in ("none", "minimal", "low", "medium", "high", "xhigh", "max") and level not in levels:
                levels.append(level)
        choices[slug] = {"label": entry.get("display_name") or slug, "levels": levels,
                         "default": entry.get("default_reasoning_level")}
    if not choices:
        raise ValueError("No models are available for this ChatGPT account. Check the plan and its permissions.")
    return choices


def models():
    return list(model_catalog())


def _events(source, cancel):
    pending = []
    size = 0
    for raw in source:
        if cancel.is_set():
            raise InterruptedError("Cancelled")
        line = raw.decode("utf-8").rstrip("\r\n")
        if line.startswith("data:"):
            pending.append(line[5:].lstrip(" "))
            size += len(line)
            if size > 4_000_000:
                raise ValueError("ChatGPT sent an oversized event.")
        elif not line and pending:
            data = "\n".join(pending)
            pending.clear()
            size = 0
            if data != "[DONE]":
                yield json.loads(data)


def completion(messages, model, cancel, *, effort="default", observe_usage=None, cache_key=None, output_delta=None):
    prompt_input = (
        [{"role": "developer", "content": messages[0]["content"]}, *messages[1:]]
        if messages and messages[0].get("role") == "system"
        else list(messages)
    )
    body = {"model": model or models()[0], "store": False, "stream": True,
            "input": prompt_input}
    if cache_key:
        body["prompt_cache_key"] = str(cache_key)
    if effort and effort != "default":
        body["reasoning"] = {"effort": effort}
    chunks = []
    with _open("/responses", body) as stream:
        for event in _events(stream, cancel):
            kind = event.get("type")
            if kind == "response.output_text.delta":
                chunks.append(event["delta"])
                if output_delta:
                    output_delta(event["delta"])
            elif kind == "response.completed":
                response = event.get("response", {})
                if response.get("status") != "completed":
                    raise ValueError("ChatGPT did not complete this response.")
                usage = response.get("usage") or {}
                total = usage.get("input_tokens")
                cached = (usage.get("input_tokens_details") or {}).get("cached_tokens")
                if observe_usage:
                    if type(total) is int and type(cached) is int and 0 <= cached <= total:
                        observe_usage(cached, total - cached)
                    else:
                        observe_usage(None, None)
                if not chunks:
                    chunks = [c["text"] for item in response.get("output", []) if item.get("type") == "message"
                              for c in item.get("content", []) if c.get("type") == "output_text"]
                if not chunks:
                    raise ValueError("ChatGPT completed without returning planner text.")
                return "".join(chunks)
            elif kind in {"error", "response.failed", "response.incomplete"}:
                raise ValueError(f"ChatGPT reported {kind}. Check the account, model and quota. No API fallback.")
    raise ValueError("ChatGPT stream ended before completion. No draft accepted.")

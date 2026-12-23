"""ChatGPT plan inference through OpenAI's supported public Responses API."""
import json
import re
from urllib import error

from . import chatgpt_auth as auth, usage_log


class _SummaryUnsupported(ValueError):
    """The endpoint specifically rejected the optional summary parameter."""


def _open(path, body=None):
    headers = {"Authorization": "Bearer " + auth.credential()}
    if body is not None:
        headers.update({"Content-Type":"application/json", "Accept":"text/event-stream"})
    try:
        return auth.open_request(auth.RESOURCE + path, headers=headers,
                                 body=json.dumps(body).encode() if body is not None else None, timeout=90)
    except error.HTTPError as exc:
        with exc:
            if exc.code in (400,422) and (body or {}).get("reasoning",{}).get("summary"):
                try:
                    detail=json.loads(exc.read(16384)).get("error",{})
                    param=detail.get("param")
                    code=detail.get("code")
                    if param in ("reasoning.summary","reasoning[summary]") and (
                            code in ("unsupported_parameter","unsupported_value","unknown_parameter")
                            or re.search(r"not supported|does not support|unsupported|unknown parameter",
                                         str(detail.get("message","")),re.I)):
                        raise _SummaryUnsupported("Summary parameter unsupported") from None
                except (json.JSONDecodeError,UnicodeError,AttributeError,OSError):
                    pass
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
        fast = ("fast" in (entry.get("additional_speed_tiers") or []) or
                any(isinstance(t,dict) and t.get("id")=="priority" for t in (entry.get("service_tiers") or [])))
        summary = (entry.get("supports_reasoning_summaries") is not False
                   and entry.get("supports_reasoning_summary_parameter") is not False
                   and (entry.get("supports_reasoning_summaries") is True
                        or entry.get("supports_reasoning_summary_parameter") is True))
        choices[slug] = {"fast": fast, "summary":summary, "window":entry.get("context_window"),"label": entry.get("display_name") or slug, "levels": levels,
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


class SummaryStream:
    """Merge public summary events, never the raw or encrypted reasoning item."""
    def __init__(self, emit):
        self.emit = emit
        self.parts = {}
        self.indices = {}

    def _push(self, index, part, text, *, delta=False):
        if not self.emit or not isinstance(text,str) or not text:
            return
        key = (index,part)
        previous = self.parts.get(key,"")
        if not delta:
            if not text.startswith(previous):
                return
            text = text[len(previous):]
        if text:
            separator = "\n\n" if self.parts and key not in self.parts else ""
            self.parts[key] = previous + text
            self.emit(separator + text)

    def item(self, item, index):
        if not isinstance(item,dict) or item.get("type")!="reasoning":
            return
        index=self.indices.get(item.get("id"),index)
        for i, part in enumerate(item.get("summary") or []):
            if isinstance(part,dict) and part.get("type")=="summary_text":
                self._push(index,i,part.get("text"))

    def feed(self, event):
        kind=event.get("type","")
        index=event.get("output_index",0)
        if event.get("item_id"):
            index=self.indices.setdefault(event["item_id"],index)
        part=event.get("summary_index",0)
        if kind=="response.reasoning_summary_text.delta":
            self._push(index,part,event.get("delta"),delta=True)
        elif kind=="response.reasoning_summary_text.done":
            self._push(index,part,event.get("text"))
        elif kind=="response.reasoning_summary_part.done":
            value=event.get("part") or {}
            if value.get("type")=="summary_text":
                self._push(index,part,value.get("text"))
        elif kind=="response.output_item.done":
            self.item(event.get("item"),index)


def completion(messages, model, cancel, *, effort="default", observe_usage=None, cache_key=None,
               output_delta=None, fast=False, activity=None, summary_supported=True):
    prompt_input = (
        [{"role": "developer", "content": messages[0]["content"]}, *messages[1:]]
        if messages and messages[0].get("role") == "system"
        else list(messages)
    )
    body = {"model": model or models()[0], "store": False, "stream": True,
            "input": prompt_input}
    if fast:
        body["service_tier"]="priority"
    if cache_key:
        body["prompt_cache_key"] = str(cache_key)
    if effort and effort not in ("default","off"):
        body["reasoning"] = {"effort": effort}
    if activity and summary_supported and effort not in ("off","none"):
        body.setdefault("reasoning",{})["summary"]="auto"
    chunks = []
    summaries = SummaryStream(activity)
    try:
        response_stream = _open("/responses", body)
    except _SummaryUnsupported:
        if cancel.is_set():
            raise InterruptedError("Cancelled")
        retry = {**body,"reasoning":dict(body["reasoning"])}
        retry["reasoning"].pop("summary")
        if not retry["reasoning"]:
            del retry["reasoning"]
        usage_log.retry()
        response_stream = _open("/responses", retry)
    with response_stream as stream:
        for event in _events(stream, cancel):
            kind = event.get("type")
            summaries.feed(event)
            if kind == "response.output_text.delta":
                chunks.append(event["delta"])
                if output_delta:
                    output_delta(event["delta"])
            elif kind == "response.completed":
                response = event.get("response", {})
                if response.get("status") != "completed":
                    raise ValueError("ChatGPT did not complete this response.")
                for index,item in enumerate(response.get("output", [])):
                    summaries.item(item,index)
                usage = response.get("usage") or {}
                total = usage.get("input_tokens")
                cached = (usage.get("input_tokens_details") or {}).get("cached_tokens")
                usage_log.tokens(total, usage.get("output_tokens"), cached)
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

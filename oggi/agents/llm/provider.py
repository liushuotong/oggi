"""Model transports and native tool-call replay for oggi agents."""
import base64
import io
import json
import os
import queue
import re
import stat
from functools import lru_cache
from pathlib import Path
import subprocess
import sys
import time
import threading
from typing import Any
from urllib.parse import urlsplit

from . import actions, usage_log
from .context import ToolReply
from .deltas import AnswerStream
from .http_worker import activity_text
from .policy import ModelEndpointError, RetryConfig, classify_exception, run_with_policy, trim_messages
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


_SCREENSHOT_LIMIT = 20 * 1024 * 1024


def _check_png(data):
    try:
        from PIL import Image
    except ImportError:
        raise RuntimeError("当前环境缺少 Pillow，无法验证截图。") from None
    if (len(data) > _SCREENSHOT_LIMIT or not data.startswith(b"\x89PNG\r\n\x1a\n")
            or not data.endswith(b"\0\0\0\0IEND\xae\x42\x60\x82")):
        raise ValueError("Invalid screenshot")
    try:
        with Image.open(io.BytesIO(data), formats=["PNG"]) as image:
            if image.width * image.height > 42_000_000 or image.is_animated:
                raise ValueError("Invalid screenshot dimensions")
            image.verify()
    except Image.DecompressionBombError:
        raise ValueError("Oversized screenshot") from None


def _screenshot_data(paths):
    """Only accept PNGs created in the desktop's private screenshot directory."""
    if not isinstance(paths, list) or len(paths) > 8:
        raise RuntimeError("每轮最多添加 8 张截图。")
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    folder = state / "oggi" / "screenshots"
    remaining = _SCREENSHOT_LIMIT
    images = []
    try:
        if folder.is_symlink() or folder.parent.is_symlink():
            raise ValueError()
        root = folder.resolve(strict=True)
        for name in paths:
            if not isinstance(name, str):
                raise ValueError()
            path = Path(name)
            if (not path.is_absolute() or path.parent not in (folder, root)
                    or not re.fullmatch("[0-9a-f]{32}[.]png", path.name)):
                raise ValueError()
            file = root / path.name
            before = file.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                raise ValueError()
            if before.st_size > remaining:
                raise RuntimeError("每轮截图合计不得超过 20 MiB。")
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            with os.fdopen(os.open(file, flags), "rb") as stream:
                if not os.path.samestat(before, os.fstat(stream.fileno())):
                    raise ValueError()
                data = stream.read(remaining + 1)
            if len(data) != before.st_size:
                raise ValueError()
            remaining -= len(data)
            _check_png(data)
            images.append(base64.b64encode(data).decode("ascii"))
    except (ValueError, SyntaxError, OSError):
        raise RuntimeError("截图已丢失、损坏或格式无效，请重新粘贴。") from None
    return images


def supports_computer_image(mode, model, api=None) -> bool:
    """Whether this chat transport can send an explicitly requested window image."""
    from ..research import visual
    options = api or {}
    capabilities = options.get("capabilities") or {}
    if (not model or options.get("purpose", "chat") != "chat"
            or options.get("supports_images") is False or capabilities.get("images") is False
            or capabilities.get("computer_image") is False):
        return False
    return bool(visual.route_type(("", mode, model, {"provider": options.get("provider", "openai")})))


def _valid_frame(value):
    if not isinstance(value, str) or len(value) > 4 * ((_SCREENSHOT_LIMIT + 2) // 3):
        return False
    try:
        _check_png(base64.b64decode(value, validate=True))
    except (ValueError, SyntaxError, OSError, RuntimeError):
        return False
    return True


def completion(mode, messages, model, cancel, *, api=None):
    options = api or {}
    end = options.get("activity_end")
    status = "failed"
    images = options.get("turn_images")
    # Consume the frame before any logging or transport copies of the options.
    # Retries of this request can still use it. No subsequent model call can.
    frame = options.pop("computer_frame", None)
    if options.get("purpose", "chat") != "chat":
        frame = None
    without_frame = False
    rejected_frame = False

    def omit_frame(reason):
        nonlocal frame, without_frame
        frame = None
        without_frame = True
        notify = options.get("computer_image_notice")
        if callable(notify):
            notify(reason)

    if frame is not None:
        if images:
            omit_frame("本次保留手动添加的图片，未附加电脑窗口截图。")
        elif not supports_computer_image(mode, model, options):
            omit_frame("当前连接不支持电脑截图，使用窗口文字和控件信息。")
        elif not _valid_frame(frame):
            omit_frame("电脑截图无效或过大，使用窗口文字和控件信息。")
    if images or frame:
        from ..research import visual
        route = ("", mode, model, {"provider": options.get("provider", "openai")})
    if images:
        if not visual.route_type(route):
            raise RuntimeError("当前连接不支持截图，请切换到支持图片的模型，或移除截图。")
        images = _screenshot_data(images)

    def wire_messages(active):
        # Keep the image bytes out of the planner, context compaction, and checkpoints.
        if not images and not frame and not without_frame:
            return active
        if not active or active[-1].get("role") != "user" or not isinstance(active[-1].get("content"), str):
            raise RuntimeError("请在聊天消息中添加截图。")
        content = active[-1]["content"]
        if without_frame:
            content += ("\nNo Computer Use screenshot was delivered. Use the observed accessibility tree "
                        "and element IDs. Do not guess image coordinates.")
        if images or frame:
            content = visual.message(route, content, images or [frame], media_type="image/png")
        return [*active[:-1], {**active[-1], "content": content}]

    def attempt(state):
        nonlocal rejected_frame
        active = state.get("messages") if state.get("messages") is not None else messages
        try:
            return _completion(mode, wire_messages(active), model, cancel, api=api)
        except (ModelEndpointError, ValueError) as exc:
            if (images and isinstance(exc, ModelEndpointError) and exc.status in (400, 415, 422)
                    and re.search(r"image|vision|multimodal|media.type", exc.body, re.I)):
                raise RuntimeError(f"接口拒绝了截图（HTTP {exc.status}），请检查模型的图片支持和大小限制。") from None
            if not frame:
                raise
            code = classify_exception(exc).status
            if code not in (400, 415, 422):
                raise
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Cancelled") from None
            rejected_frame = True
            omit_frame(f"电脑截图请求被拒绝（HTTP {code}），改用窗口文字和控件信息。")
        if mode == "chatgpt":
            usage_log.retry()
        return _completion(mode, wire_messages(active), model, cancel, api=api)

    def accepted():
        options.pop("turn_images", None)
        if rejected_frame:
            # Cache only after the same request succeeded without the frame.
            # ModelContext resets these capabilities when the identity changes.
            options.setdefault("capabilities", {})["computer_image"] = False

    def recover(failure, state):
        current = state.get("messages") if state.get("messages") is not None else messages
        hook = options.get("context_recover")
        compacted = hook(current) if callable(hook) else None
        if compacted is None:
            compacted = trim_messages(current)
        if not compacted or compacted == current:
            return False
        state["messages"] = list(compacted)
        return True

    if mode != "api":
        try:
            if mode in ("codex", "chatgpt"):
                with usage_log.attempt(mode, model, options, cancel):
                    answer = attempt({"messages": messages})
            else:
                answer = _completion(mode, messages, model, cancel, api=api)
            status = "completed"
            accepted()
            return answer
        finally:
            if end:
                end("cancelled" if cancel is not None and cancel.is_set() else status)

    reset = options.get("answer_reset")
    on_event = options.get("retry_event")
    sleeper = options.get("retry_sleeper")
    try:
        answer = run_with_policy(
            attempt, cancel=cancel, config=RetryConfig.from_api(options),
            recover=recover, validate=options.get("response_validator") if callable(options.get("response_validator")) else None,
            on_reset=reset if callable(reset) else None,
            on_event=on_event if callable(on_event) else None,
            sleeper=sleeper if callable(sleeper) else None,
            rng=options.get("retry_rng"), initial_messages=messages,
        )
        status = "completed"
        accepted()
        return answer
    finally:
        if end:
            end("cancelled" if cancel is not None and cancel.is_set() else status)


def _completion(mode, messages, model, cancel, *, api=None):
    if mode == "codex":
        from . import codex_cli
        return codex_cli.completion(messages, model, cancel)
    if mode == "chatgpt":
        from . import chatgpt
        options = {}
        if api and api.get("fast"):
            options["fast"] = True
        if api and api.get("model_activity"):
            options["activity"] = api["model_activity"]
            options["summary_supported"] = api.get("summary_supported",True)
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
                       "defer_stream_retry": usage_log.guarded_retry(),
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
                    raise ModelEndpointError("Model HTTP request worker exited unexpectedly.", kind="stream_incomplete")
                if envelope.get("stream_retry"):
                    usage_log.retry()
                    continue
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
        if envelope.get("deferred_stream_retry") and payload.get("stream"):
            usage_log.retry()
            plain = {**payload, "stream": False}
            plain.pop("stream_options", None)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for the model endpoint.")
            return _post_json(endpoint, plain, api_key=api_key, timeout_seconds=remaining,
                              cancel=cancel, anthropic=anthropic)
        if envelope.get("tools_unsupported"):
            raise ToolsUnsupported("This model does not accept native tools.")
        if "error" in envelope:
            raise ModelEndpointError(
                envelope["error"], status=envelope.get("status"),
                retry_after=envelope.get("retry_after"), kind=envelope.get("error_kind"),
                code=envelope.get("code"), phase=envelope.get("phase"), body=envelope.get("body", ""))
        return envelope["response"]


def _tool_reply(calls, *, reasoning=None, content=None, replay=None):
    ids = set()
    for call in calls:
        # The planner checks names against this turn's tools, so one invalid
        # request can receive an error without losing its siblings.
        name = call["function"]["name"]
        if not isinstance(name, str) or not name:
            raise ValueError("Missing tool name.")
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
            arguments = [
                fn["arguments"] if fn.get("name", "next_action") == "next_action" else fn["name"] + ": " + fn["arguments"]
                for fn in (call["function"] for call in msg["tool_calls"])
            ]
            history.append({"role": "assistant", "content": "\n".join(arguments)})
        elif msg["role"] == "tool":
            history.append({"role": "user", "content": "Tool observation:\n" + msg["content"]})
        else:
            history.append({"role": msg["role"], "content": msg["content"]})
    return history


def _anthropic(api, model, messages, functions, report):
    base = api["base_url"].rstrip("/")
    payload = {"model": model, "system": messages[0]["content"], "max_tokens": 4096,
               "messages": _anthropic_history(messages[1:])}
    if api.get("effort") not in (None, "default", "off"):
        payload["output_config"] = {"effort": api["effort"]}
    if functions:
        payload["tools"] = [{"name": fn["name"], "description": fn.get("description", ""),
                             "input_schema": fn["parameters"]} for fn in functions]
        if urlsplit(base).hostname == "api.anthropic.com":
            payload["cache_control"] = {"type": "ephemeral"}
    response = json.loads(_post_json(base + "/messages", payload, api_key=api["api_key"],
                                     timeout_seconds=90, anthropic=True, cancel=api.get("cancel")))
    usage = response.get("usage") or {}
    hit, fresh = usage.get("cache_read_input_tokens"), usage.get("input_tokens")
    usage_log.separate_tokens(fresh, usage.get("output_tokens"), hit, usage.get("cache_creation_input_tokens"))
    if report:
        report(hit, fresh + (usage.get("cache_creation_input_tokens") or 0) if isinstance(fresh, int) else None)
    blocks = response["content"]
    if activity := api.get("model_activity"):
        for block in blocks:
            if block.get("type") == "thinking" and block.get("thinking"):
                activity(block["thinking"])
    calls = [_call(b["id"], b["name"], b["input"]) for b in blocks if b["type"] == "tool_use"]
    if calls:
        if response.get("stop_reason") == "max_tokens":
            raise ValueError("Incomplete tool arguments.")
        return _tool_reply(calls, replay=blocks)
    return unwrap_json("".join(b["text"] for b in blocks if b["type"] == "text"))


def _pi(api, model, messages, functions, report):
    from .pi import request
    result = request({"action": "complete", "provider": api["provider"][3:], "model": model,
                      "key": api["api_key"], "effort": api.get("effort"), "messages": messages,
                      "tools": functions or []}, 90, cancel=api.get("cancel"))
    if result.get("toolsUnsupported"):
        raise ToolsUnsupported("This model does not accept native tools.")
    if activity := api.get("model_activity"):
        for note in result.get("activity", []):
            activity(note)
    usage = result.get("usage") or {}
    usage_log.separate_tokens(usage.get("input"), usage.get("output"), usage.get("cacheRead"), usage.get("cacheWrite"))
    if report:
        fresh = usage.get("input")
        report(usage.get("cacheRead"),
               fresh + (usage.get("cacheWrite") or 0) if isinstance(fresh, int) else None)
    if replay := result.get("assistant"):
        blocks = [b for b in replay["content"] if b["type"] == "toolCall"]
        if replay.get("stopReason") == "length" or any(b.get("argumentsError") for b in blocks):
            raise ValueError("Incomplete tool arguments.")
        return _tool_reply([_call(b["id"], b["name"], b["arguments"]) for b in blocks], replay=replay)
    return unwrap_json(result["text"])


def _chat_cache(usage):
    """Normalize Chat Completions cache counters without inventing measurements.

    DeepSeek may send only one side (hit or miss). When the total is known,
    derive the other side so the request still counts in the cache meter.
    """
    total = usage.get("prompt_tokens")
    hit = usage.get("prompt_cache_hit_tokens")
    if hit is None:
        hit = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    miss = usage.get("prompt_cache_miss_tokens")
    if type(total) is int and 0 <= total <= 10**12:
        if hit is None and type(miss) is int and 0 <= miss <= total:
            hit = total - miss
        elif miss is None and type(hit) is int and 0 <= hit <= total:
            miss = total - hit
        if type(hit) is int and type(miss) is int and hit + miss != total:
            return None, None
    if any(value is not None and (type(value) is not int or not 0 <= value <= 10**12) for value in (hit, miss)):
        return None, None
    return hit, miss


def _chat(api, model, messages, functions, report):
    payload = {"model": model, "messages": [m.get("_replay", m) for m in messages], "stream": False}
    effort = api.get("effort")
    if api.get("provider") == DEEPSEEK:
        if effort in (None, "default"):
            effort = DEEPSEEK_DEFAULT_EFFORT
        payload["thinking"] = {"type": "disabled" if effort == "off" else "enabled"}
    if effort not in (None, "default", "off"):
        payload["reasoning_effort"] = effort
    if functions:
        payload["tools"] = [{"type": "function", "function": fn} for fn in functions]
        if "tools" in api:
            payload["tool_choice"] = "auto"
        elif api.get("provider") == DEEPSEEK:
            payload["tool_choice"] = {"type": "function", "function": {"name": functions[0]["name"]}}
    activity = api.get("model_activity")
    options = {}
    received_activity = False

    def on_activity(note):
        nonlocal received_activity
        received_activity = True
        activity(note)

    if api.get("answer_delta"):
        payload.update(stream=True, stream_options={"include_usage": True})
        options["output_delta"] = AnswerStream(api["answer_delta"], api.get("actions", ()),
                                               allow_prose="tools" in api).feed
    if activity:
        payload.update(stream=True, stream_options={"include_usage": True})
        options["activity"] = on_activity
    raw = _post_json(api["base_url"].rstrip("/") + "/chat/completions", payload, api_key=api["api_key"], timeout_seconds=240 if api.get("research_cycle") else 90, cancel=api.get("cancel"), **options)
    response = json.loads(raw)
    usage = response.get("usage") or {}
    hit, miss = _chat_cache(usage)
    usage_log.tokens(usage.get("prompt_tokens"), usage.get("completion_tokens"), hit, miss)
    if report:
        report(hit, miss)
    message = response["choices"][0]["message"]
    if activity and not received_activity:
        note = activity_text(message)
        if note.strip():
            activity(note)
    if message.get("tool_calls"):
        if response["choices"][0].get("finish_reason") in ("length", "content_filter"):
            raise ValueError("Incomplete tool arguments.")
        replay = None
        if "reasoning_details" in message:
            replay = {"role": "assistant", **{k: message[k] for k in
                      ("content", "tool_calls", "reasoning_content", "reasoning_details") if k in message}}
        return _tool_reply(message["tool_calls"], reasoning=message.get("reasoning_content"),
                           content=message.get("content"), replay=replay)
    return unwrap_json(message["content"])


def _responses_history(messages):
    # Stateless function calls carry their own call_id. Do not depend on a
    # server-side response record or send Chat Completions message fields.
    items = []
    for msg in messages:
        if msg.get("tool_calls"):
            for call in msg["tool_calls"]:
                items.append({"type": "function_call", "call_id": call["id"],
                              "name": call["function"]["name"], "arguments": call["function"]["arguments"]})
        elif msg["role"] == "tool":
            items.append({"type": "function_call_output", "call_id": msg["tool_call_id"], "output": msg["content"]})
        else:
            items.append({"role": msg["role"], "content": msg["content"]})
    return items


def _responses(api, model, messages, functions, report):
    history = _responses_history(messages) if "tools" in api else _text_history(messages)
    payload = {"model": model, "input": history, "store": False}
    effort = api.get("effort")
    if effort not in (None,"default","off"):
        payload["reasoning"] = {"effort": effort}
    activity = api.get("model_activity")
    capabilities = api.setdefault("capabilities", {})
    public = api["base_url"].rstrip("/") == "https://api.openai.com/v1"
    if (activity and effort not in ("none", "off") and api.get("request_summary", public)
            and capabilities.get("reasoning_summary", True)):
        payload.setdefault("reasoning", {})["summary"] = "auto"
        if api.get("request_summary"):
            payload["stream"] = True
    if functions:
        payload["tools"] = [{"type": "function", **fn, "strict": False} for fn in functions]
    received = False

    def publish(note):
        nonlocal received
        received = True
        activity(note)

    def post(body):
        return _post_json(api["base_url"].rstrip("/") + "/responses", body,
                          api_key=api["api_key"], timeout_seconds=240 if api.get("research_cycle") else 90,
                          cancel=api.get("cancel"), activity=publish if activity else None)

    try:
        raw = post(payload)
    except ModelEndpointError as exc:
        # Do not retry authentication, quota, or unrelated request errors.
        if (exc.status not in (400, 422) or not payload.get("reasoning", {}).get("summary")
                or not re.search(r"reasoning(?:\.summary|\[summary\])", exc.body, re.I)
                or not re.search(r"unsupported|not supported|does not support|unknown|unrecognized|not allowed", exc.body, re.I)):
            raise
        capabilities["reasoning_summary"] = False
        retry = dict(payload)
        retry.pop("stream", None)
        retry.pop("reasoning")
        if effort not in (None, "default", "off"):
            retry["reasoning"] = {"effort": effort}
        usage_log.retry()
        raw = post(retry)
    response = json.loads(raw)
    if response.get("status") not in (None, "completed") or response.get("error"):
        raise ValueError("Responses request did not complete.")
    usage=response.get("usage") or {}
    total=usage.get("input_tokens")
    hit=(usage.get("input_tokens_details") or {}).get("cached_tokens")
    usage_log.tokens(total, usage.get("output_tokens"), hit)
    if report:
        report(hit,total-hit if type(hit) is int and type(total) is int else None)
    if activity and not received:
        from .http_worker import SummaryStream
        summaries = SummaryStream(activity)
        for index, item in enumerate(response.get("output", [])):
            summaries.item(item, index)
    calls=[]
    text=[]
    for item in response.get("output", []):
        if item.get("type")=="function_call":
            calls.append({"id": item["call_id"], "type": "function",
                          "function": {"name": item["name"], "arguments": item["arguments"]}})
        elif item.get("type")=="message":
            text.extend(c["text"] for c in item["content"] if c.get("type")=="output_text")
    if calls:
        return _tool_reply(calls)
    if not text:
        raise ValueError("Responses endpoint returned no text.")
    return unwrap_json("".join(text))


def _tool(allowed, suggest):
    tool = actions.function(allowed)
    if suggest:
        tool["function"]["parameters"]["properties"]["next_steps"] = {"type":"array","items":{"type":"string"}}
    return tool


@lru_cache(maxsize=64)
def _schema_size(allowed_key, suggest):
    return len(json.dumps(_tool(list(allowed_key), suggest)).encode())


def schema_size(allowed, suggest):
    return _schema_size(tuple(allowed), bool(suggest))


def complete(api, model, messages):
    name = api.get("provider", "openai")
    transport = {"anthropic": _anthropic, "responses": _responses}.get(name, _chat)
    if name.startswith("pi:") and name != DEEPSEEK:
        transport = _pi
    capabilities = api.setdefault("capabilities", {})
    if "tools" in api:
        functions = [tool["function"] for tool in api["tools"]]
    elif api.get("actions"):
        functions = [_tool(api["actions"], api.get("suggest_next"))["function"]]
    else:
        functions = []
    report = api.get("observe_usage")
    if functions and capabilities.get("tools", True):
        try:
            with usage_log.attempt(name, model, api, api.get("cancel")):
                return transport(api, model, messages, functions, report)
        except ToolsUnsupported:
            capabilities["tools"] = False
    with usage_log.attempt(name, model, api, api.get("cancel")):
        # Responses still needs call IDs paired with their tool outputs on
        # a final (tools=[]) turn. A provider that rejected tools gets prose.
        keep_pairs = name == "responses" and "tools" in api and capabilities.get("tools", True)
        return transport(api, model, messages if keep_pairs else _text_history(messages), None, report)


def unwrap_json(text):
    text = text.strip()
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].lower() in {"```json", "```"} and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return text

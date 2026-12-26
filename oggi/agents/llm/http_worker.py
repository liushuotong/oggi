"""Serve one blocking urllib request over private pipes, so cancellation closes its socket."""
import errno
import http.client
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request

USER_AGENT = "oggi"


class _DirectEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # An authenticated prompt belongs to the configured endpoint.
        return None


def activity_text(message):
    """Take one displayable stream only, ignoring signatures and encrypted blocks."""
    for name in ("reasoning_content", "reasoning", "reasoning_text", "thinking"):
        value = message.get(name)
        if isinstance(value, str) and value:
            return value
    details = message.get("reasoning_details")
    if isinstance(details, list):
        parts = []
        for part in details:
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind not in ("reasoning.summary", "reasoning.text", "summary_text"):
                continue
            text = part.get("summary") or part.get("text")
            if isinstance(text, str):
                parts.append(text)
        return "".join(parts)
    return ""


def read_chat_stream(response, progress, fragment=None):
    """Assemble a Chat Completions SSE reply, keeping indexed tool calls separate."""
    message = {"role": "assistant", "content": ""}
    calls = {}
    usage = {}
    pending = ""
    last_update = 0
    finished = False
    sent = 0
    for line in response:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        if not data:
            continue
        chunk = json.loads(data)
        if chunk.get("error"):
            raise ValueError("Stream returned an error")
        usage = chunk.get("usage") or usage
        for choice in chunk.get("choices", []):
            if choice.get("index", 0) != 0:
                continue
            finished |= bool(choice.get("finish_reason"))
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str):
                message["content"] += delta["content"]
            if isinstance(delta.get("reasoning_content"), str):
                message["reasoning_content"] = message.get("reasoning_content", "") + delta["reasoning_content"]
            pending += activity_text(delta)
            # Flush before the first answer/tool fragment, even on a short response.
            if pending and (delta.get("content") or delta.get("tool_calls") or
                            time.monotonic() - last_update >= .08) and pending.strip():
                progress(pending)
                pending = ""
                last_update = time.monotonic()
            if fragment and not calls and not delta.get("tool_calls") and delta.get("content"):
                fragment(delta["content"])
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(part["index"], {"id": "", "type": "function",
                                                        "function": {"name": "", "arguments": ""}})
                call["id"] += part.get("id") or ""
                for key in ("name", "arguments"):
                    call["function"][key] += (part.get("function") or {}).get(key) or ""
                if (fragment and len(calls) == 1 and part["index"] == 0 and not message["content"]
                        and call["function"]["name"] == "next_action"):
                    args = call["function"]["arguments"]
                    if len(args) > sent:
                        fragment(args[sent:])
                        sent = len(args)
    if not finished:
        raise ValueError("Incomplete model stream")
    if pending.strip():
        progress(pending)
    if calls:
        message["tool_calls"] = [calls[i] for i in sorted(calls)]
    return {"choices": [{"message": message}], "usage": usage}


def request_headers(body, *, messages=False):
    headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
    if body.get("anthropic"):
        messages = True
    if messages:
        headers["anthropic-version"] = "2023-06-01"
        if body["api_key"]:
            headers["x-api-key"] = body["api_key"]
    elif body["api_key"]:
        headers["Authorization"] = "Bearer " + body["api_key"]
    return headers


def request(body, on_retry=None):
    req = urllib.request.Request(body["endpoint"], headers=request_headers(body),
                                 data=json.dumps(body["payload"], ensure_ascii=False).encode())
    try:
        with urllib.request.build_opener(_DirectEndpoint).open(req, timeout=body["timeout"]) as response:
            if body["payload"].get("stream") and response.headers.get_content_type() == "text/event-stream":
                def progress(note):
                    print(json.dumps({"activity": note}), flush=True)
                def fragment(text):
                    print(json.dumps({"fragment": text}), flush=True)
                return {"response": json.dumps(read_chat_stream(response, progress, fragment if body.get("deltas") else None))}
            return {"response": response.read().decode("utf-8")}
    except urllib.error.HTTPError as exc:
        with exc:
            # Redirects are final here. For other errors, a missing diagnostic
            # body must not discard the status or Retry-After we already received.
            try:
                raw_err = b"" if 300 <= exc.code < 400 else exc.read(16_384)
            except (OSError, http.client.HTTPException):
                raw_err = b""
            text_err = raw_err.decode("utf-8", errors="replace")
            detail = text_err.lower()
            if exc.code in {400, 404, 422}:
                # Retry once without SSE only for an explicit capability rejection.
                if (body["payload"].get("stream")
                        and re.search(r"\bstream(?:ing|_options)?\b", detail)
                        and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                    plain = {**body["payload"], "stream": False}
                    plain.pop("stream_options", None)
                    if on_retry:
                        on_retry()
                    return request({**body, "payload": plain, "deltas": False})
                if ("tools" in body["payload"] and re.search(r"\btools?\b|function.calling", detail)
                        and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                    return {"tools_unsupported": True}
            return {"error": f"model endpoint returned HTTP {exc.code}", "status": exc.code,
                    "retry_after": exc.headers.get("Retry-After") if exc.headers else None,
                    "phase": "headers", "body": text_err[:2000]}
    except (OSError, ValueError) as exc:
        code = getattr(exc, "errno", None)
        err_name = errno.errorcode.get(code) if type(code) is int and code > 0 else None
        reason = getattr(exc, "reason", None)
        reason_code = getattr(reason, "errno", None) if isinstance(reason, OSError) else None
        reason_name = errno.errorcode.get(reason_code) if type(reason_code) is int and reason_code > 0 else None
        names = {err_name, reason_name}
        if isinstance(exc, ssl.SSLError) or isinstance(reason, ssl.SSLError):
            kind = "tls"
        elif isinstance(exc, socket.gaierror) or isinstance(reason, socket.gaierror) or names & {
                "ENOTFOUND", "EAI_AGAIN", "ENETUNREACH", "EHOSTUNREACH", "ENETDOWN"}:
            kind = "unreachable"
        elif isinstance(exc, TimeoutError) or isinstance(reason, TimeoutError) or "ETIMEDOUT" in names:
            kind = "timeout"
        elif "Incomplete model stream" in str(exc):
            kind = "stream_incomplete"
        elif isinstance(exc, ValueError):
            kind = "decode"
        else:
            kind = "network"
        return {"error": f"Could not read the model endpoint response ({type(exc).__name__}).",
                "status": None, "error_kind": kind, "code": err_name or reason_name}


if __name__ == "__main__":
    def retry():
        print(json.dumps({"stream_retry": True}), flush=True)
    json.dump(request(json.load(sys.stdin), retry), sys.stdout)

"""Serve one blocking urllib request over private pipes, so cancellation closes its socket."""
import json
import re
import sys
import time
import urllib.error
import urllib.request


class _DirectEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # An authenticated prompt belongs to the configured endpoint.
        return None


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
            for key in ("content", "reasoning_content"):
                if value := delta.get(key):
                    message[key] = message.get(key, "") + value
            if fragment and not calls and not delta.get("tool_calls") and delta.get("content"):
                fragment(delta["content"])
            if note := delta.get("reasoning_content"):
                pending += note
                if time.monotonic() - last_update >= 1 and pending.strip():
                    progress(pending)
                    pending = ""
                    last_update = time.monotonic()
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
    headers = {"Content-Type": "application/json"}
    if body.get("anthropic"):
        messages = True
    if messages:
        headers["anthropic-version"] = "2023-06-01"
        if body["api_key"]:
            headers["x-api-key"] = body["api_key"]
    elif body["api_key"]:
        headers["Authorization"] = "Bearer " + body["api_key"]
    return headers


def request(body):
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
            if exc.code in {400, 404, 422}:
                detail = exc.read(16_384).decode("utf-8", errors="replace").lower()
                # Retry once without SSE only for an explicit capability rejection.
                if (body["payload"].get("stream") and body.get("deltas")
                        and re.search(r"\bstream(?:ing|_options)?\b", detail)
                        and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                    plain = {**body["payload"], "stream": False}
                    plain.pop("stream_options", None)
                    return request({**body, "payload": plain, "deltas": False})
                if ("tools" in body["payload"] and re.search(r"\btools?\b|function.calling", detail)
                        and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                    return {"tools_unsupported": True}
            return {"error": f"model endpoint returned HTTP {exc.code}"}
    except (OSError, ValueError) as exc:
        return {"error": f"Could not read the model endpoint response ({type(exc).__name__})."}


if __name__ == "__main__":
    json.dump(request(json.load(sys.stdin)), sys.stdout)

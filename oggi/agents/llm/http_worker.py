"""Serve one blocking urllib request over private pipes, so cancellation closes its socket."""
import json
import re
import sys
import urllib.error
import urllib.request


class _DirectEndpoint(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # An authenticated prompt belongs to the configured endpoint.
        return None


def request(body):
    headers = {"Content-Type": "application/json"}
    if body.get("anthropic"):
        headers["anthropic-version"] = "2023-06-01"
        if body["api_key"]:
            headers["x-api-key"] = body["api_key"]
    elif body["api_key"]:
        headers["Authorization"] = "Bearer " + body["api_key"]
    req = urllib.request.Request(body["endpoint"], headers=headers,
                                 data=json.dumps(body["payload"], ensure_ascii=False).encode())
    try:
        with urllib.request.build_opener(_DirectEndpoint).open(req, timeout=body["timeout"]) as response:
            return {"response": response.read().decode("utf-8")}
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code in {400, 404, 422} and "tools" in body["payload"]:
                detail = exc.read(16_384).decode("utf-8", errors="replace").lower()
                if (re.search(r"\btools?\b|function.calling", detail)
                        and re.search(r"not support|unsupported|not allowed|unknown (field|parameter)|unrecognized", detail)):
                    return {"tools_unsupported": True}
            return {"error": f"model endpoint returned HTTP {exc.code}"}
    except (OSError, ValueError) as exc:
        return {"error": f"Could not read the model endpoint response ({type(exc).__name__})."}


if __name__ == "__main__":
    json.dump(request(json.load(sys.stdin)), sys.stdout)

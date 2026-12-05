"""HTTP transport for OpenAI-compatible model endpoints."""
import json
import urllib.error
import urllib.request
from typing import Any

def _post_json(endpoint: str, payload: dict[str, Any], *, api_key: str, timeout_seconds: int = 120) -> str:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    http_request = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(http_request, timeout=timeout_seconds) as response:
            return response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"model endpoint returned HTTP {exc.code} ({exc.reason})") from exc

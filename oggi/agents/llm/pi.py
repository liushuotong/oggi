"""Invoke pi-ai's provider transports without starting the pi coding agent."""
import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path


def request(payload, timeout):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("The pi provider catalog needs Node.js 22.19 or later. See the /api setup in the README.")
    try:
        result = subprocess.run([node, str(Path(__file__).with_name("pi_adapter.mjs"))],
                                input=json.dumps(payload), capture_output=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("The pi provider request timed out.") from exc
    if result.returncode:
        if payload["action"] in {"catalog", "model_ids"}:
            raise RuntimeError("Pi catalog unavailable. Install the pi-ai runtime as described in the README.")
        message = result.stderr.strip()
        raise RuntimeError(message if message.startswith("Provider request failed") else "Pi could not run this provider request.")
    return json.loads(result.stdout)


@lru_cache(maxsize=1)
def catalog():
    return request({"action": "catalog"}, 10)


@lru_cache(maxsize=64)
def model_ids(provider):
    return request({"action": "model_ids", "provider": provider}, 5)


@lru_cache(maxsize=64)
def effort_levels(provider, model):
    return request({"action": "effort_levels", "provider": provider, "model": model}, 10)

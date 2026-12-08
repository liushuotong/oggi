"""Invoke pi-ai's provider transports without starting the pi coding agent."""
import json
import shutil
import subprocess
import time
from functools import lru_cache
from pathlib import Path


def request(payload, timeout, cancel=None):
    node = shutil.which("node")
    if not node:
        raise RuntimeError("The pi provider catalog needs Node.js 22.19 or later. See the /api setup in the README.")
    data = json.dumps(payload)
    deadline = time.monotonic() + timeout
    with subprocess.Popen([node, str(Path(__file__).with_name("pi_adapter.mjs"))],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          encoding="utf-8") as result:
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("The pi provider request timed out.")
                try:
                    stdout, stderr = result.communicate(data, timeout=min(.1, remaining) if cancel is not None else remaining)
                    break
                except subprocess.TimeoutExpired:
                    data = None
        finally:
            if result.poll() is None:
                result.kill()
                result.communicate()
    if result.returncode:
        if payload["action"] in {"catalog", "model_ids"}:
            raise RuntimeError("Pi catalog unavailable. Install the pi-ai runtime as described in the README.")
        message = stderr.strip()
        raise RuntimeError(message if message.startswith("Provider request failed") else "Pi could not run this provider request.")
    return json.loads(stdout)


@lru_cache(maxsize=1)
def catalog():
    return request({"action": "catalog"}, 10)


@lru_cache(maxsize=64)
def model_ids(provider):
    return request({"action": "model_ids", "provider": provider}, 5)


@lru_cache(maxsize=64)
def effort_levels(provider, model):
    return request({"action": "effort_levels", "provider": provider, "model": model}, 10)

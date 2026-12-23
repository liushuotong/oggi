"""Opt-in desktop research transport through the signed-in local Antigravity CLI."""
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time

from . import usage_log

DEFAULT = "gemini-4-neon-high"
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}")


def executable():
    return shutil.which("agy")


def _env():
    names = {"HOME", "USER", "LOGNAME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
             "SYSTEMROOT", "PATH", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL",
             "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE",
             "SSL_CERT_DIR", "XDG_CONFIG_HOME", "XDG_DATA_HOME"}
    return {k: v for k, v in os.environ.items() if k.upper() in names}


def models():
    binary = executable()
    if binary:
        try:
            with tempfile.TemporaryDirectory() as work:
                result = subprocess.run([binary, "models"], cwd=work, env=_env(),
                    timeout=15, capture_output=True, stdin=subprocess.DEVNULL, encoding="utf-8")
            if result.returncode == 0:
                return list(dict.fromkeys(key for line in result.stdout.splitlines()
                    if _MODEL.fullmatch(key := line.partition("\t")[0].strip())))
        except (OSError, subprocess.TimeoutExpired, UnicodeError):
            pass
    return []


def validate(model):
    if not executable() or not _MODEL.fullmatch(model):
        raise ValueError("请检查 Antigravity 安装和模型名称 / Check Antigravity installation and model")


def _run(cmd, payload, cancel, *, timeout=310):
    with tempfile.TemporaryDirectory(prefix="oggi-writing-") as work, subprocess.Popen(
            cmd, cwd=work, env=_env(), start_new_session=os.name == "posix",
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        deadline = time.monotonic() + timeout
        try:
            while not cancel.is_set():
                if time.monotonic() >= deadline:
                    raise TimeoutError("Antigravity timed out")
                try:
                    out, _ = proc.communicate(payload, timeout=.3)
                    break
                except subprocess.TimeoutExpired:
                    payload = None
            else:
                raise InterruptedError("Cancelled")
        finally:
            if proc.poll() is None:
                try:
                    if os.name == "posix":
                        os.killpg(proc.pid, signal.SIGKILL)
                    else:
                        proc.kill()
                except ProcessLookupError:
                    pass
                proc.wait()
        if proc.returncode:
            raise ValueError("Antigravity failed")
    for line in reversed(out.splitlines()):
        event = json.loads(line)
        if event.get("event") == "result":
            result = event["result"]
            if result.get("status") == "SUCCESS" and result.get("response", "").strip():
                return result
            break
    raise ValueError("Missing Antigravity response")


def completion(messages, model, cancel, session_id, *, timeout=300):
    validate(model)
    cmd = [executable(), "--model", model, "--mode", "plan", "--sandbox",
           "--input-format", "stream-json", "--output-format", "stream-json",
           "--print-timeout", f"{timeout}s", "-p", ""]
    content = "\n\n".join(m["content"] for m in messages)
    payload = json.dumps({"event":"user", "message":{"content":content}}, ensure_ascii=False) + "\n"
    with usage_log.attempt("antigravity", model, {"session_id":session_id,"purpose":"research"}, cancel):
        result = _run(cmd, payload.encode(), cancel, timeout=timeout+10)
        usage = result.get("usage") or {}
        usage_log.tokens(usage.get("input_tokens"), usage.get("output_tokens"), usage.get("cache_read_tokens"))
        return result["response"]

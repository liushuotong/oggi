"""Optional personal Codex CLI transport. Credentials remain with the official CLI."""
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time

from . import usage_log


def _env():
    names = {"HOME", "USER", "LOGNAME", "PATH", "TMPDIR", "LANG", "LC_ALL", "TERM", "CODEX_HOME",
             "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    return {k: v for k, v in os.environ.items() if k.upper() in names}


def _binary():
    path = shutil.which("codex")
    if not path:
        raise ValueError("Install the official Codex CLI and sign in with ChatGPT, or use /login for OGGI sign-in.")
    return path


def status():
    with tempfile.TemporaryDirectory(prefix="oggi-codex-login-") as temp:
        result = subprocess.run([_binary(), "login", "status"], cwd=temp, env=_env(),
                                capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
    if result.returncode or not re.search(r"logged in (?:using|with) chatgpt", result.stdout + result.stderr, re.I):
        raise ValueError("No local Codex ChatGPT login. Run 'codex login' in a terminal, then /login codex. "
                         "An API-key login cannot use the ChatGPT plan.")
    return "Codex ChatGPT login confirmed. OGGI will use this local Codex account."


def _object(fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


def _schema(*, computer=False):
    string = {"type": "string"}
    integer = {"type": "integer"}
    strings = {"type":"array", "items":string}
    step = _object({"tool":string, "args":strings, "inputs":strings, "outputs":strings, "stdout":{"type":["string","null"]}})
    steps = {"type":"array", "items":step}
    variants = {"sources":{"source":string,"query":string,"focus":string}, "reply":{"text":string}, "help":{"tool":string}, "list":{"path":string},
                "find":{"path":string, "patterns":strings}, "read_text":{"path":string,"offset":integer,"length":integer},
                "result":{"path":string}, "check":{"steps":steps}, "plan":{"text":string, "steps":steps}}
    variants.update({action: {"text": string} for action in ("ask", "explain", "hold", "decline")})
    variants["approve"] = {"review_id": string}
    variants["workflow"] = {"text": string, "args": strings}
    variants.update({
        "grep": {"pattern": string, "path": string},
        "write_file": {"path": string, "content": string},
        "edit_file": {"path": string, "old_string": string, "new_string": string},
        "run_command": {"command": string, "cwd": string, "timeout": integer},
        "mcp": {"args": strings}, "table": {"path": string}, "offer_check": {"target": string},
    })
    variants["delegate"] = {"tasks": strings}
    if computer:
        from ..tools.computer_use import FIELDS
        variants["computer_use"] = {name:spec if name=="op" else {"anyOf":[spec,{"type":"null"}]}
                                    for name,spec in FIELDS.items()}
    return _object({"response":{"anyOf":[_object({"action":{"type":"string","enum":[action]}, **fields})
                                        for action, fields in variants.items()]}})


def _event_answer(output):
    answer = None
    completed = False
    lines = output.strip().splitlines()
    if len(lines) == 1:
        # Some local wrappers already return the final schema object directly.
        return json.loads(lines[0])["response"]
    for line in lines:
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event.get("type")
        if kind == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                answer = item["text"]
        elif kind == "turn.completed":
            completed = True
            usage = event.get("usage") or {}
            usage_log.tokens(usage.get("input_tokens"), usage.get("output_tokens"),
                             usage.get("cached_input_tokens"))
        elif kind == "turn.failed":
            raise ValueError("Codex turn failed.")
    if not completed or not answer:
        raise ValueError("No final Codex answer.")
    return json.loads(answer)["response"]


def completion(messages, model, cancel):
    status()
    with tempfile.TemporaryDirectory(prefix="oggi-codex-turn-") as temp:
        schema = Path(temp) / "action.json"
        schema.write_text(json.dumps(_schema(computer="computer_use" in messages[0]["content"])))
        cmd = [_binary(), "-a", "never", "exec", "--ignore-user-config", "--ephemeral",
               "--json", "--skip-git-repo-check", "--sandbox", "read-only", "-c", 'model_provider="openai"',
               "-c", 'forced_login_method="chatgpt"', "-c", 'web_search="disabled"',
               "-c", "project_doc_max_bytes=0", "--disable", "apps", "--disable", "shell_tool",
               "--disable", "unified_exec", "--disable", "multi_agent", "--output-schema", str(schema)]
        if model:
            cmd += ["--model", model]
        cmd.append("-")
        prompt = (messages[0]["content"] + "\nReturn your action in the response field required by the schema. "
                  "Do not run commands or access files. OGGI performs observations.\n" +
                  json.dumps(messages[1:], ensure_ascii=False))
        with subprocess.Popen(cmd, cwd=temp, env=_env(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, start_new_session=True) as proc:
            deadline = time.monotonic() + 120
            try:
                while True:
                    if cancel.is_set():
                        raise InterruptedError("Codex planning cancelled.")
                    if time.monotonic() >= deadline:
                        raise ValueError("Codex planning timed out. No API fallback.")
                    try:
                        out, errors = proc.communicate(prompt, timeout=.25)
                        break
                    except subprocess.TimeoutExpired:
                        prompt = None
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.communicate()
        if proc.returncode:
            if re.search(r"quota|rate.limit|usage.limit|429", errors, re.I):
                raise ValueError("Codex plan usage limit reached. No API fallback.")
            raise ValueError("Codex planning failed. Check 'codex login status', the selected model and CLI version. No API fallback.")
        try:
            response = _event_answer(out)
            if not isinstance(response, dict):
                raise ValueError("Expected a planner action")
            return json.dumps(response, ensure_ascii=False)
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Codex returned an invalid structured response.") from exc

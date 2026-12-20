"""Local supervisor with operator-pinned adapters, heartbeat and cancellation."""

import json
import os
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

from .engine import Engine, encode, require


class InferenceFailure(RuntimeError):
    """The adapter failed before submitting and its failure was journaled."""

    def __init__(self, message, version):
        super().__init__(message)
        self.version = version


def terminate(proc):
    if proc.poll() is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    else:
        proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGKILL)
        else:
            proc.kill()
        proc.wait()


def execute(engine, job, packet, argv, cwd, env, timeout):
    run_id = job["run_id"]
    start = time.monotonic()
    next_beat = start + 20
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        start_new_session=os.name == "posix",
    )
    data = encode(packet).encode()
    try:
        while True:
            left = timeout - (time.monotonic() - start)
            if left <= 0:
                raise TimeoutError("Adapter timeout")
            try:
                raw, _ = proc.communicate(data, timeout=min(1, left))
                if proc.returncode:
                    raise subprocess.CalledProcessError(proc.returncode, argv[0])
                require(len(raw) <= 262144, "Adapter output exceeds 256 KiB")
                return json.loads(raw)
            except subprocess.TimeoutExpired:
                data = None
                status = engine.research_status(run_id)
                require(
                    status["state"] == "running" and status["attempts"] == job["attempts"],
                    "Attempt revoked",
                )
                if time.monotonic() >= next_beat:
                    engine.task_heartbeat(run_id, job["token"], uuid4().hex, 90)
                    next_beat = time.monotonic() + 20
    finally:
        terminate(proc)


def _packet(engine, job):
    packet = {
        k: job[k]
        for k in (
            "run_id",
            "version",
            "workflow",
            "stage",
            "question",
            "inputs",
            "contract",
            "history",
            "arms",
            "winner",
            "frozen",
            "finding",
            "attempts",
        )
        if k in job
    }
    packet["artifacts"] = engine.research_export(job["run_id"])["artifacts"]
    return packet


def work(engine: Engine, run_id: str, config_path: Path, steps: int = 1) -> dict:
    """Advance one run until it needs review or reaches a boundary."""
    require(1 <= steps <= 100, "steps must be 1..100")
    config_path = config_path.resolve()
    config = json.loads(config_path.read_text(encoding="utf8"))
    if "roles" not in config and "author" in config:
        from .auto import adapters, settings

        config = {"roles": adapters(config_path, settings(config_path))}
    for _ in range(steps):
        status = engine.research_status(run_id)
        if status["state"] != "ready":
            return status
        stage = status["stage"]
        if status["workflow"] == "operator-project-v1":
            from .projects import adapter as build

            adapter = build(config_path, engine.path.parent, status)[stage]
        else:
            adapter = config["roles"].get(stage)
        if not adapter:
            return status | {"waiting_for": stage}
        command = adapter["argv"]
        require(
            isinstance(command, list)
            and command
            and all(isinstance(s, str) and s for s in command),
            "Invalid argv",
        )
        argv = [sys.executable if part == "{python}" else part for part in command]
        timeout = adapter.get("timeout", 300)
        require(type(timeout) is int and 1 <= timeout <= 86400, "Invalid timeout")
        env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "TMPDIR", "SYSTEMROOT", *adapter.get("env_vars", []))
            if k in os.environ
        }
        if command[1:2] == ["-m"] and command[2].startswith("oggi.agents.research."):
            # Use this installation even when running from a source checkout.
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[3])
            argv.insert(1, "-P")
        for key, name in adapter.get("env_map", {}).items():
            env[key] = os.environ[name]
        # The run cannot choose commands, adapters, credentials or the working directory.
        job = engine.task_claim(
            run_id,
            adapter["agent"],
            uuid4().hex,
            90,
            expected_version=status["version"],
            reserve_usd=adapter.get("reserve_usd"),
        )
        usage = {}
        try:
            response = execute(
                engine, job, _packet(engine, job), argv, config_path.parent, env, timeout
            )
            require(isinstance(response, dict), "Adapter must return a JSON object")
            usage = response.get("usage") or {}
            if "error" in response:
                raise ValueError(str(response["error"]) + ": " + str(response.get("detail", "")))
            require(isinstance(response.get("result"), dict), "Adapter must return a result object")
            engine._runner_submit(
                run_id,
                job["token"],
                uuid4().hex,
                response["result"],
                response.get("action", "advance"),
                usage,
            )
        except (Exception, KeyboardInterrupt) as exc:
            reason = f"Adapter failure: {type(exc).__name__}"
            if isinstance(exc, subprocess.CalledProcessError):
                reason += f" (exit {exc.returncode})"
            elif isinstance(exc, ValueError) and not isinstance(exc, json.JSONDecodeError):
                reason += ": " + str(exc)[:160]
            failed = None
            for report in (usage, {}):
                try:
                    failed = engine.task_fail(run_id, job["token"], uuid4().hex, reason, report)
                    break
                except (ValueError, TypeError, AttributeError):
                    continue
            if isinstance(exc, KeyboardInterrupt):
                raise
            message = f"{stage} adapter failed. {reason}. Inspect before retry."
            if (failed and stage in {"scope", "ideas", "critique", "freeze", "draft", "review", "meta_review"}
                    and status["workflow"] == "discovery-v1"
                    and (isinstance(exc, (TimeoutError, subprocess.TimeoutExpired, json.JSONDecodeError))
                         or str(exc).startswith(("TimeoutError:", "TimeoutExpired:", "JSONDecodeError:",
                             "ValueError: Invalid response", "ValueError: Missing chair response",
                             "ValueError: Insufficient independent", "ValueError: Both independent",
                             "ValueError: Client did not return JSON", "ValueError: Invalid required proposal",
                             "ValueError: Missing draft text", "ValueError: Unsupported proposal evidence")))):
                raise InferenceFailure(message, failed["version"]) from None
            raise RuntimeError(message) from None
    return engine.research_status(run_id)


def supervise(engine, run_ids, config_path, poll=2, parallel=2, once=False, shutdown=None):
    """Follow only explicitly authorized run IDs. Never redispatch an ambiguous lease."""
    require(
        0.1 <= poll <= 3600 and 1 <= parallel <= 16 and run_ids, "Invalid polling or concurrency"
    )
    watched = set(run_ids)
    last = {}

    def tick(rid):
        try:
            s = work(engine, rid, config_path, 1)
            return s.get("waiting_for")
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            return str(exc)[:200]

    with ThreadPoolExecutor(max_workers=parallel) as pool:
        active = {}
        while watched and not (shutdown and shutdown.is_set()):
            for rid in list(watched):
                if rid in active and not active[rid].done():
                    continue
                issue = active.pop(rid).result() if rid in active else None
                status = engine.research_status(rid)
                marker = (
                    status["state"],
                    status["stage"],
                    status["version"],
                    issue,
                    status["lease_expired"],
                )
                if last.get(rid) != marker:
                    print(
                        encode(
                            {
                                k: status[k]
                                for k in ("run_id", "state", "stage", "version", "lease_expired")
                            }
                            | {"attention": issue}
                        ),
                        flush=True,
                    )
                    last[rid] = marker
                if status["state"] in ("stopped", "completed", "cancelled", "exhausted"):
                    watched.remove(rid)
                elif status["state"] == "ready":
                    active[rid] = pool.submit(tick, rid)
            if once:
                for future in active.values():
                    if message := future.result():
                        print(encode({"attention": message}), flush=True)
                break
            if watched:
                if shutdown:
                    shutdown.wait(poll)
                else:
                    time.sleep(poll)

"""Dispatch one assistant batch in call order, parallelizing adjacent local reads."""
from concurrent.futures import ThreadPoolExecutor
import json
import shlex
import time
from uuid import uuid4

from ..execution.executor import safe_detail
from ..tools import workspace_tools


PARALLEL = {"list", "find", "read_text", "result", "grep", "help"}
READS = PARALLEL | {"table", "sources", "check", "mcp"}
WRITES = {"write_file", "edit_file", "run_command"}


def batch_results(requests, dispatch, cancel):
    def one(obj):
        if cancel.is_set():
            raise InterruptedError("Cancelled")
        if "_error" in obj:
            return obj["_error"]
        try:
            return dispatch(obj)
        except InterruptedError:
            raise
        except Exception as exc:
            return "Tool error: " + safe_detail(str(exc), 1500)

    results = []
    while len(results) < len(requests):
        i = len(results)
        j = i
        while j < len(requests) and requests[j].get("action") in PARALLEL:
            j += 1
        if j - i > 1:
            with ThreadPoolExecutor(max_workers=min(4, j-i)) as pool:
                results.extend(pool.map(one, requests[i:j]))
        else:
            results.append(one(requests[i]))
    return results


def workspace_result(obj, api, root, cancel, turn_id, execution):
    name = obj["action"]
    args = {k: v for k, v in obj.items() if k != "action"}
    checker = api.get("permission_check")
    if name in WRITES:
        if execution is None:
            raise PermissionError("This turn cannot execute commands or write files.")
        execution.require_open()
        if checker:
            checker("execute", name)
    label = args.get("command") or args.get("path") or ""
    if isinstance(args.get("argv"), list):
        label = shlex.join(map(str, args["argv"]))
    title = safe_detail(f"{name} {label}", 384, api.get("api_key", ""))
    emit = api.get("execution_detail")
    started = time.monotonic()
    identifier = "tool-" + uuid4().hex

    def update(status, output="", error=""):
        if emit:
            emit({"id": identifier, "title": title, "status": status,
                  "output": output, "error": error, "elapsed_ms": int(1000*(time.monotonic()-started))})

    update("running")
    try:
        result = workspace_tools.execute(name, args, root, cancel, turn_id, permission_check=checker)
        if name == "run_command":
            result["output"] = safe_detail(result.get("output"), 6000, api.get("api_key", ""))
            if result["status"] == "failed":
                err = result.get("error") or f"exit {result['returncode']}"
                failure = execution.failure(title, err, root / result["log"], result["output"])
                result["repairs_left"] = failure["repairs_left"]
        observation = json.dumps(result, ensure_ascii=False)
        update(result.get("status", "completed"), result.get("output", observation), result.get("error", ""))
        return observation
    except Exception as exc:
        update("cancelled" if isinstance(exc, InterruptedError) else "failed", error=str(exc))
        if name == "run_command" and not isinstance(exc, InterruptedError):
            execution.failure(title, str(exc))
        raise

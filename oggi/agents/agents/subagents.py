"""Run independent, read-only assignments and return reports in assignment order."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import inspect
import threading


def collect_reports(tasks, ask, progress, cancel, observe_usage, *, runtime=None, session_id="", agent_ids=None):
    try:
        parameters = list(inspect.signature(ask).parameters.values())
        variable = any(p.kind == p.VAR_POSITIONAL for p in parameters)
        with_inbox = variable or len(parameters) >= 4
        with_ids = variable or len(parameters) >= 3
    except (TypeError, ValueError):
        with_ids = False

    def investigate(task, agent_id):
        usage = []
        inbox_ids = []
        heartbeat_stop = None
        heartbeat_thread = None
        try:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            if runtime is not None:
                runtime.update_agent(agent_id, status="running", error="")
                heartbeat_stop = threading.Event()
                def heartbeat():
                    while not heartbeat_stop.wait(5):
                        try:
                            if not runtime.heartbeat_agent(agent_id):
                                return
                        except Exception:
                            return
                heartbeat_thread = threading.Thread(target=heartbeat, name="oggi-agent-heartbeat", daemon=True)
                heartbeat_thread.start()
            observer = lambda hit, miss: usage.append((hit, miss))
            if with_inbox:
                report = ask(task, observer, agent_id, inbox_ids)
            elif with_ids:
                report = ask(task, observer, agent_id)
            else:
                report = ask(task, observer)
            result = {"task": task, "status": "reported", "report": report[:6000]}
            if agent_id:
                result["id"] = agent_id
            if len(report) > 6000:
                result["truncated"] = True
            if runtime is not None:
                runtime.complete_agent(agent_id, result["report"], session=session_id, inbox_ids=inbox_ids)
        except InterruptedError:
            if runtime is not None:
                runtime.update_agent(agent_id, status="paused", error="已取消，可恢复")
            raise
        except Exception as exc:
            # One malformed answer must not discard the other independent reports.
            result = {"task": task, "status": "failed",
                      "error": (str(exc) or type(exc).__name__)[:400]}
            if agent_id:
                result["id"] = agent_id
            if runtime is not None:
                runtime.update_agent(agent_id, status="failed", error=result["error"])
                runtime.send(session_id, result["error"], session=session_id, sender=agent_id, kind="error")
        finally:
            if heartbeat_stop is not None:
                heartbeat_stop.set()
            if heartbeat_thread is not None:
                heartbeat_thread.join(timeout=1)
        return result, usage

    if agent_ids is not None and (len(agent_ids) != len(tasks) or len(set(agent_ids)) != len(agent_ids)):
        raise ValueError("Persistent subagent IDs do not match the assignments.")
    identifiers = list(agent_ids or [""] * len(tasks))
    if runtime is not None and agent_ids is None:
        identifiers = [runtime.create_agent(task, session=session_id)["id"] for task in tasks]
    reports = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="oggi-subagent") as pool:
        pending = {}
        for index, task in enumerate(tasks):
            progress(f"oggi · {' '.join(task.split())[:120]}", "tool")
            pending[pool.submit(investigate, task, identifiers[index])] = index
        for future in as_completed(pending):
            report, usage = future.result()
            index = pending[future]
            reports[index] = report
            if observe_usage:
                for hit, miss in usage:
                    observe_usage(hit, miss)
            phase = "tool_ok" if report["status"] == "reported" else "tool_error"
            progress(f"oggi · {report['status']}", phase)
    return reports

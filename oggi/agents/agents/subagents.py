"""Run independent, read-only assignments and return reports in assignment order."""
from concurrent.futures import ThreadPoolExecutor, as_completed


def collect_reports(tasks, ask, progress, cancel, observe_usage):
    def investigate(task):
        usage = []
        try:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            report = ask(task, lambda hit, miss: usage.append((hit, miss)))
            result = {"task": task, "status": "reported", "report": report[:6000]}
            if len(report) > 6000:
                result["truncated"] = True
        except InterruptedError:
            raise
        except Exception as exc:
            # One malformed answer must not discard the other independent reports.
            result = {"task": task, "status": "failed",
                      "error": (str(exc) or type(exc).__name__)[:400]}
        return result, usage

    reports = [None] * len(tasks)
    with ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="oggi-subagent") as pool:
        pending = {}
        for index, task in enumerate(tasks):
            progress(f"Subagent {index + 1} · {' '.join(task.split())[:120]}", "tool")
            pending[pool.submit(investigate, task)] = index
        for future in as_completed(pending):
            report, usage = future.result()
            index = pending[future]
            reports[index] = report
            if observe_usage:
                for hit, miss in usage:
                    observe_usage(hit, miss)
            phase = "tool_ok" if report["status"] == "reported" else "tool_error"
            progress(f"Subagent {index + 1} · {report['status']}", phase)
    return reports

"""Bookkeeping for one conversation turn. The existing executor still runs each plan."""
import re

from ..analysis_dag.plan import display
from ..analysis_dag.readiness import inspect_plan
from .executor import _tail, file_version, safe_detail
from .results import available_outputs


_DISCUSSION = re.compile(
    r"(?:只|仅)(?:需要|要|做|给我|给|看|进行)?(?:方案|计划|规划|设计|讨论|分析|解释|评估|建议|思路)"
    r"|先(?:给我|给|看|做|出|写|拟|提供)?(?:一个|一份|个|下)?(?:方案|计划|规划|设计方案|讨论|解释|思路)"
    r"|(?:先设计|先规划|方案.{0,4}我看看|等我确认|确认后再|先别动)"
    r"|(?:不要|不用|别|暂不|无需|禁止|不必|不)(?:实际|直接|开始|自动|先)?(?:执行|运行|跑|计算|动手|操作|改|写|下载)"
    r"|\b(?:plan|design|discussion|analysis|advice|explanation|dry[ -]?run) only\b"
    r"|\b(?:only|just) (?:plan|design|discuss|explain|analy[sz]e|propose|suggest)\b"
    r"|\b(?:no|do not|don't|without|never) (?:actually )?(?:run|execute|execution|running|executing|edit|write|change|modify|download)\b"
    r"|\b(?:dry[ -]?run|plan an? |propose an? |design an? )", re.I)


def discussion_only(message):
    return bool(_DISCUSSION.search(message))


def outputs(step):
    return [*step.get("outputs", []), *([step["stdout"]] if step.get("stdout") else [])]


class TurnExecution:
    def __init__(self, session, options):
        self.session = session
        self.root = session.workspace.resolve()
        self.limit = options["max_auto_fix"]
        self.errors = []
        self.done = {}
        self.leftovers = set()

    def require_open(self):
        policy = self.session.permission_policy
        if self.session.cancel.is_set():
            raise InterruptedError("Cancelled")
        if policy.load()["mode"] != "open" or not policy.options()["auto_execute"]:
            raise PermissionError("自动执行已关闭。")
        if self.exhausted:
            raise PermissionError("本轮自动修复次数已用完。")

    @property
    def exhausted(self):
        return len(self.errors) > self.limit

    def failure(self, command, error, log="", tail=""):
        clean = lambda value, size: safe_detail(value, size, self.session.api.get("api_key", ""))
        entry = dict(command=clean(command, 600), error=clean(error, 1200),
                     log=str(log), output=clean(tail, 4000))
        self.errors.append(entry)
        remaining = max(0, self.limit + 1 - len(self.errors))
        self.session.emit("progress_delta", {"message": f"执行未完成，剩余修复次数 {remaining}", "phase": "tool_error"})
        return {**entry, "repairs_left": remaining}

    def summary(self):
        lines = ["自动修复次数已用完。"]
        for i, item in enumerate(self.errors, 1):
            lines.append(f"{i}. {item['command']}  {item['error']}")
            if item["log"]:
                lines.append("日志 " + item["log"])
        tail = next((item["output"] for item in reversed(self.errors) if item["output"]), "")
        if tail:
            lines.extend(["末尾输出", tail])
        return "\n".join(lines)

    def _signature(self, step):
        paths = [self.root / p for p in step["inputs"] + outputs(step)]
        return [file_version(p) if p.exists() else None for p in paths]

    def run(self, draft):
        self.require_open()
        session = self.session
        remaining = []
        for step in draft:
            key = display(step)
            if key in self.done and self.done[key][0] == self._signature(step):
                continue
            remaining.append(step)
        if not remaining:
            return {"status": "already_completed", "available_outputs": available_outputs(session.result, self.root)}
        # Never remove partial files or overwrite a completed upstream result on a retry.
        protected = self.leftovers | { (self.root / p).resolve()
            for _, item in self.done.values() for p in outputs(item) }
        conflicts = [p for step in remaining for p in outputs(step)
                     if (self.root / p).resolve() in protected and (self.root / p).exists()]
        if conflicts:
            raise ValueError(f"Preserve existing outputs and choose fresh paths for the remaining steps: {conflicts}")
        session.steps = remaining
        session.review_id = None
        report = inspect_plan(remaining, self.root)
        if report["issues"]:
            error = self.failure(display(remaining[report["issues"][0]["step"]-1]),
                                 " ".join(i["message"] for i in report["issues"]))
            return {"status": "blocked", "failure": error, "issues": report["issues"]}
        self.require_open()
        path, record = session.run_plan(automatic=True)
        if record["status"] == "cancelled" or session.cancel.is_set():
            raise InterruptedError("Cancelled")
        result = {"status": record["status"], "manifest": str(path)}
        for step, item, brief in zip(remaining, record["steps"], session.result["steps"], strict=True):
            if item["status"] == "completed":
                self.done[display(step)] = self._signature(step), {**brief, "manifest": str(path)}
            elif item["status"] in ("blocked", "failed") and "failure" not in result:
                log = path.parent / item["log"] if item.get("log") else None
                self.leftovers.update((self.root / name).resolve() for name in outputs(step) if (self.root / name).exists())
                result["failure"] = self.failure(display(step), item.get("error"), log or "", _tail(log, False))
                result["returncode"] = item.get("returncode")
                result["partial_outputs"] = [str(p) for p in self.leftovers]
        session.result["steps"] = [brief for _, brief in self.done.values()] + [
            row for row in session.result["steps"] if row["status"] != "completed"]
        result["completed"] = [item["tool"] for _, item in self.done.values()]
        result["available_outputs"] = available_outputs(session.result, self.root)
        if record["status"] != "completed":
            session.steps = [s for s, item in zip(remaining, record["steps"]) if item["status"] != "completed"]
        session.emit("planbox_update", session.planbox())
        return result

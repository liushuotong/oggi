"""Check declared file dependencies and direct executables before starting a plan."""
from ..tools import registry as tools


def inspect_plan(steps, workspace):
    produced = {}
    issues = []
    dependencies = []
    for number, item in enumerate(steps, 1):
        upstream = set()
        errors = []
        try:
            tools.command(item["tool"], item["args"])
        except ValueError as exc:
            errors.append(str(exc))
        for name in item["inputs"]:
            path = (workspace / name).resolve()
            if path in produced:
                upstream.add(produced[path])
            elif not path.exists():
                errors.append(f"Missing input: {name}")
        stdout = item.get("stdout")
        if stdout:
            path = (workspace / stdout).resolve()
            if path.exists() or path in produced:
                errors.append(f"Output already exists or is produced by an earlier step: {stdout}")
        for name in item["outputs"] + ([stdout] if stdout else []):
            produced[(workspace / name).resolve()] = number
        issues.extend({"step": number, "tool": item["tool"], "message": error} for error in errors)
        dependencies.append(sorted(upstream))
    return {"status": "blocked" if issues else "ready", "issues": issues, "depends_on": dependencies}


def describe_readiness(report):
    lines = [f"Plan check: {report['status']}"]
    for number, upstream in enumerate(report["depends_on"], 1):
        if upstream:
            lines.append(f"Step {number} uses output from step(s) " + ", ".join(map(str, upstream)))
    lines.extend(f"Step {issue['step']} ({issue['tool']}): {issue['message']}" for issue in report["issues"])
    return "\n".join(lines)

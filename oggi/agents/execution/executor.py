"""Execute reviewed steps locally and record their outcomes."""
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import re
import time

import oggi
from ..analysis_dag.plan import display, parse, validate
from ..analysis_dag.readiness import inspect_plan
from ..tools import registry as tools

# Only bounded, printable previews travel over the UI bridge. Keep raw logs and
# model observations in their existing locations, out of the event stream.
_CONTROL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|$))")
_SENSITIVE = re.compile(
    r"authorization|bearer\s|cookie|password|passwd|secret|credential|private[ _-]*key|"
    r"(?:api|access|client|auth)[ _-]*key|token[\"']?\s*[:= ]|"
    r"(?:https?|ssh)://[^\s/]*@|https?://\S*\?|sk-[a-z0-9_-]{8,}|"
    r"gh[pousr]_[a-z0-9]+|eyJ[\w-]+\.[\w-]+\.[\w-]+|[a-z0-9_+/=-]{52,}", re.I)


def safe_detail(value, limit=4096, secret=""):
    value = str(value or "")
    if len(value) > 16384:
        # Never display a truncated first line that may have lost its key name.
        value = "…\n" + value[-16384:].partition("\n")[2]
    if secret:
        value = value.replace(secret, "[redacted]")
    for name, credential in os.environ.items():
        if len(credential) >= 6 and re.search(r"key|token|secret|password|credential", name, re.I):
            value = value.replace(credential, "[redacted]")
    value = _CONTROL.sub("", value)
    lines = []
    for line in value.splitlines():
        clean = "".join(c for c in line if c.isprintable() or c == "\t")
        lines.append("[redacted]" if _SENSITIVE.search(clean) else clean)
    return "\n".join(lines)[-limit:]


def _tail(path, running):
    if not path:
        return ""
    try:
        with path.open("rb") as handle:
            offset = max(0, handle.seek(0, os.SEEK_END) - 16384)
            handle.seek(offset)
            chunk = handle.read(16384)
    except OSError:
        return ""
    if b"\0" in chunk:
        return ""
    if offset:
        chunk = chunk.partition(b"\n")[2]
    if running:
        # Avoid disclosing the first part of a credential split across writes.
        chunk = chunk.rpartition(b"\n")[0]
    return chunk.decode("utf-8", errors="replace")


def write_record(path, record):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def file_version(path):
    stat = path.stat()
    return stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def verify_outputs(outputs, before):
    files = {path.resolve() for path in outputs if path.is_file()}
    for path in outputs:
        if path.is_dir() and any(path.resolve() in file.parents for file in files):
            # The declared directory is a container. Its declared files below
            # are checked individually, including when a file was updated in place.
            continue
        if not path.is_file() or file_version(path) == before.get(path):
            raise ValueError(f"Expected new or updated output: {path}")


def execute(steps, workspace, cancel, progress, *, on_update=None):
    from ..runtime import changes
    with changes.mutation(workspace):
        return _execute(steps, workspace, cancel, progress, on_update=on_update)


def _execute(steps, workspace, cancel, progress, *, on_update=None):
    steps = validate(steps)
    run_root = workspace / ".oggi" / "agent-runs"
    run_root.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="run-", dir=run_root))
    record = {"workspace": str(workspace), "oggi_version": oggi.__version__, "status": "running",
              "steps": [dict(step, status="pending") for step in steps]}
    manifest = folder / "run.json"
    def persist(detail=None):
        write_record(manifest, record)
        if on_update is not None:
            on_update(manifest, record if detail is None else {**record, "_detail": detail})

    report = inspect_plan(steps, workspace)
    record["preflight"] = report
    if report["issues"]:
        record["status"] = "blocked"
        for issue in report["issues"]:
            item = record["steps"][issue["step"] - 1]
            item["status"] = "blocked"
            item["error"] = "\n".join(filter(None, (item.get("error"), issue["message"])))
        persist()
        return manifest, record
    persist()
    for i, item in enumerate(record["steps"], 1):
        temp = None
        started = time.monotonic()
        last_output = ""
        last_poll = started

        def detail():
            running = item["status"] == "running"
            log_path = folder / item["log"] if "log" in item else None
            output = _tail(log_path, running)
            if temp:
                stdout = _tail(temp, running)
                if stdout:
                    output = safe_detail(stdout, 2048) + ("\n" + safe_detail(output, 2047) if output else "")
            return {"id": f"{folder.name}:{i}", "title": display(item), "status": item["status"],
                    "output": output, "error": item.get("error", ""),
                    "elapsed_ms": int(1000 * (time.monotonic() - started))}

        try:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            for name in item["inputs"]:
                if not (workspace / name).exists():
                    raise ValueError(f"Missing input: {name}")
            outputs = [workspace / name for name in item["outputs"]]
            before = {p: file_version(p) for p in outputs if p.is_file()}
            argv = tools.command(item["tool"], item["args"])
            item.update(argv=argv, status="running", log=f"{i:02d}-{item['tool']}.log")
            persist(detail() if on_update else None)
            progress(f"{i}/{len(steps)}  {display(item)}")
            with contextlib.ExitStack() as stack:
                log = stack.enter_context((folder / item["log"]).open("wb"))
                output = log
                if item["stdout"]:
                    dest = workspace / item["stdout"]
                    if dest.exists():
                        raise ValueError(f"Output already exists: {dest}")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    output = stack.enter_context(tempfile.NamedTemporaryFile(dir=dest.parent, delete=False))
                    temp = Path(output.name)
                proc = subprocess.Popen(argv, cwd=workspace, stdin=subprocess.DEVNULL, stdout=output,
                                        stderr=log, start_new_session=(os.name == "posix"))
                monitor = None
                if item["tool"] == "research" and not temp:
                    monitor = stack.enter_context((folder / item["log"]).open("rb"))
                while proc.poll() is None:
                    if monitor:
                        for line in monitor:
                            try:
                                event = json.loads(line)
                            except ValueError:
                                continue
                            if isinstance(event, dict) and "attempt" in event and "stage" in event:
                                progress(f"Research · {event['stage']} · attempt {event['attempt']}")
                    if on_update and time.monotonic() - last_poll >= .25:
                        last_poll = time.monotonic()
                        current = detail()
                        if current["output"] != last_output:
                            last_output = current["output"]
                            on_update(manifest, {**record, "_detail": current, "_live": True})
                    if cancel.wait(.1):
                        stop_process(proc)
                        raise InterruptedError("Cancelled")
                item["returncode"] = proc.returncode
                if proc.returncode:
                    raise ValueError(f"{item['tool']} exited {proc.returncode}. See {folder / item['log']}")
            if temp:
                if os.name == "nt":
                    os.rename(temp, dest)  # Windows fails if the destination already exists.
                else:
                    os.link(temp, dest)
            if item["tool"] == "research" and not temp:
                item["stdout"] = str((folder / item["log"]).relative_to(workspace))
            verify_outputs(outputs, before)
            if item["tool"] == "cluster":
                selection_path = workspace / Path(parse(oggi.command_parser("cluster"), item["args"]).output) / "selection.json"
                selection = json.loads(selection_path.read_text())
                item["selection_status"] = selection["status"]
            item["status"] = "completed"
        except (ValueError, OSError) as exc:
            item.update(status="cancelled" if isinstance(exc, InterruptedError) else "failed", error=str(exc))
            record["status"] = item["status"]
            break
        finally:
            final = detail() if on_update else None
            if temp is not None:
                temp.unlink(missing_ok=True)
            persist(final)
    else:
        record["status"] = "completed"
        persist()
    return manifest, record


def stop_process(proc):
    if os.name == "nt":
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if proc.poll() is None:
                proc.kill()
        proc.wait()
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            proc.poll()
            try:
                os.killpg(proc.pid, 0)  # The group may outlive its leader.
            except PermissionError:
                # Darwin can return EPERM during exit, even between poll()
                # and this probe. Retry within the existing grace period.
                # A failure to send TERM or KILL still propagates.
                pass
            time.sleep(.05)
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    finally:
        proc.wait()

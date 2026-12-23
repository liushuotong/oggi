"""Desktop background services. Importing this module never starts a GUI or registers jobs."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tomllib
import uuid
from xml.sax.saxutils import escape

_TZ = timezone(timedelta(hours=8))
_LIMIT = 128 * 1024
_WIN = sys.platform == "win32"


def _run(argv, cwd=None, env=None):
    result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=45)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).decode(errors="replace")[:1500] or
                           f"{Path(argv[0]).name}: {result.returncode}")
    return result.stdout


def _git(root, *args):
    return _run(["git", "--no-pager", "--literal-pathspecs", *args], cwd=root,
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"})


def _status(workspace):
    root = Path(os.fsdecode(_git(workspace, "rev-parse", "--show-toplevel").rstrip(b"\n")))
    records = _git(root, "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all")
    rows = [(item[:2].decode(), os.fsdecode(item[3:])) for item in records.split(b"\0") if item]
    return root, rows


def _storage():
    if _WIN:
        home = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    else:
        home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return home / "oggi" / "desktop-jobs"


def _folder(job_id):
    if not re.fullmatch("[0-9a-f]{32}", job_id):
        raise ValueError("Invalid task ID")
    return _storage() / job_id


def _runner(job_id):
    # Keep scripts out of system scheduler definitions.
    folder = _folder(job_id)
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    env = dict(os.environ)
    bins = [str(Path(sys.executable).parent)]
    if Path(sys.prefix).name=="runtime":
        package=Path(sys.prefix).parent
        bins[:0]=[str(package),str(package/"bin")]
    if _WIN:
        bins.extend(str(Path(sys.prefix) / d) for d in ("Scripts", "Library/bin"))
    env["PATH"] = os.pathsep.join([*bins, env.get("PATH", "")])
    shell = [env.get("COMSPEC", "cmd.exe"), "/d", "/c"] if _WIN else ["/bin/sh", "-c"]
    with (folder / "output.log").open("ab") as log:
        def write(text):
            log.write(f"\n{datetime.now(_TZ).isoformat(timespec='seconds')} {text}\n".encode())
            log.flush()
        write("start")
        try:
            result = subprocess.run([*shell, job["command"]], cwd=job["root"], env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                                    stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        except OSError as exc:
            write(str(exc))
            return 1
        write(f"exit {result.returncode}")
        return result.returncode


def _windows_xml(job_id, hhmm, user):
    python = Path(sys.executable)
    if python.with_name("pythonw.exe").exists():
        python = python.with_name("pythonw.exe")
    args = subprocess.list2cmdline(["-I", "-B", str(Path(__file__).resolve()), "--job", job_id])
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<Triggers><CalendarTrigger><StartBoundary>2020-01-01T{hhmm}:00+08:00</StartBoundary>
<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
<Principals><Principal id="Owner"><UserId>{escape(user)}</UserId><LogonType>InteractiveToken</LogonType>
<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
<StartWhenAvailable>false</StartWhenAvailable></Settings>
<Actions Context="Owner"><Exec><Command>{escape(str(python))}</Command>
<Arguments>{escape(args)}</Arguments></Exec></Actions></Task>"""


def _units(job_id, hhmm):
    def quote(value):
        # Escape systemd specifiers, variable expansion and command-argument quotes.
        return json.dumps(str(value).replace("%", "%%").replace("$", "$$"), ensure_ascii=False)
    cmd = f"{quote(sys.executable)} -I -B {quote(Path(__file__).resolve())} --job {job_id}"
    return {
        "service": f"[Unit]\nDescription=oggi\n[Service]\nType=oneshot\nUMask=0077\nExecStart={cmd}\n",
        "timer": ("[Unit]\nDescription=oggi\n[Timer]\n"
                  f"OnCalendar=*-*-* {hhmm}:00 Asia/Shanghai\nAccuracySec=1s\n[Install]\nWantedBy=timers.target\n"),
    }


def _schedule(job_id, action):
    folder = _folder(job_id)
    path = folder / "job.json"
    job = json.loads(path.read_text(encoding="utf-8"))
    hhmm = job["time"]
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", hhmm):
        raise ValueError("HH:MM")
    name = "oggi-" + job_id
    if _WIN:
        args = ["schtasks.exe"]
        if action == "create":
            import getpass
            domain = os.environ.get("USERDOMAIN", "")
            owner = (domain + "\\" if domain else "") + getpass.getuser()
            xml = folder / "job.xml"
            xml.write_text(_windows_xml(job_id, hhmm, owner), encoding="utf-16")
            try:
                _run(args + ["/Create", "/TN", name, "/XML", str(xml)])
            finally:
                xml.unlink(missing_ok=True)
        elif action == "delete":
            _run(args + ["/Delete", "/TN", name, "/F"])
        else:
            _run(args + ["/Change", "/TN", name, "/ENABLE" if action == "enable" else "/DISABLE"])
    elif sys.platform=="darwin":
        import plistlib
        label="org.oggi.desktop."+job_id
        agent=Path.home()/"Library/LaunchAgents"/(label+".plist")
        domain="gui/"+str(os.getuid())
        if action in ("enable","create"):
            python,runner=Path(sys.executable),Path(__file__).resolve()
            if "AppTranslocation" in str(python):
                bundle=Path("/Applications/oggi.app/Contents/Resources")
                python=bundle/"runtime/bin/python3.11"
                runner=bundle/"oggi/desktop/extras.py"
            if not python.is_file() or not runner.is_file():
                raise ValueError("Install the app in Applications first")
            h,m=map(int,hhmm.split(":"))
            local=datetime.now(_TZ).replace(hour=h,minute=m).astimezone()
            agent.parent.mkdir(parents=True,exist_ok=True)
            with agent.open("xb") as dst:
                plistlib.dump({"Label":label,"ProgramArguments":[str(python),"-I","-B",str(runner),"--job",job_id],
                               "StartCalendarInterval":{"Hour":local.hour,"Minute":local.minute},
                               "EnvironmentVariables":{"PATH":"/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"}},dst)
            try:_run(["/bin/launchctl","bootstrap",domain,str(agent)])
            except Exception:
                agent.unlink(missing_ok=True)
                raise
        elif agent.exists():
            _run(["/bin/launchctl","bootout",domain+"/"+label])
            agent.unlink()
    elif sys.platform.startswith("linux"):
        units = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd/user"
        args = ["systemctl", "--user"]
        timer = name + ".timer"
        if action == "create":
            units.mkdir(parents=True, exist_ok=True)
            written = []
            try:
                for suffix, content in _units(job_id, hhmm).items():
                    unit = units / (name + "." + suffix)
                    with unit.open("x", encoding="utf-8") as file:
                        written.append(unit)
                        file.write(content)
                _run(args + ["daemon-reload"])
                _run(args + ["enable", "--now", timer])
            except Exception:
                if len(written) == 2:
                    try:
                        _run(args + ["disable", "--now", timer])
                    except (OSError, RuntimeError, subprocess.TimeoutExpired):
                        pass
                for item in written:
                    item.unlink(missing_ok=True)
                raise
        elif action == "enable":
            _run(args + ["enable", "--now", timer])
        else:
            _run(args + ["disable", "--now", timer])
            if action == "delete":
                for suffix in (".timer", ".service"):
                    (units / (name + suffix)).unlink(missing_ok=True)
                _run(args + ["daemon-reload"])
    else:
        raise RuntimeError("Windows / Linux")
    if action == "delete":
        path.unlink()
    else:
        job["enabled"] = action != "disable"
        tmp = folder / "job.tmp"
        tmp.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)


def _create(job):
    job_id = uuid.uuid4().hex
    folder = _folder(job_id)
    folder.mkdir(mode=0o700, parents=True)
    spec = folder / "job.json"
    spec.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    try:
        _schedule(job_id, "create")
    except Exception:
        spec.unlink(missing_ok=True)
        raise


def _installed():
    from oggi.plugins import mcp_config, skills
    result = [("Skill", name, str(path)) for name, path in skills.catalog().items()]
    try:
        for name, spec in mcp_config.servers().items():
            result.append(("MCP", name, "stdio" if "command" in spec else "HTTP"))
    except (ValueError, OSError):
        result.append(("MCP", "⚠", "mcp.json"))
    config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
    if config.is_file():
        try:
            with config.open("rb") as src:
                plugins = tomllib.load(src).get("plugins", {})
            for name, info in plugins.items():
                result.append(("Codex", name, "✓" if info.get("enabled", True) else "–"))
        except (OSError, ValueError, AttributeError):
            result.append(("Codex", "⚠", "config.toml"))
    return result



def jobs(workspace,data):
    action = data.get("action","list")
    if action=="create":
        job=dict(root=str(workspace),name=data["name"].strip(),command=data["command"].strip(),time=data["time"],enabled=True)
        if not job["name"] or not job["command"]:raise ValueError("Missing name or command")
        _create(job)
    elif action in ("enable","disable","delete","log"):
        folder=_folder(data["id"])
        if json.loads((folder/"job.json").read_text())["root"]!=str(workspace):
            raise ValueError("Different workspace")
        if action=="log":
            with (folder/"output.log").open("rb") as f:
                f.seek(max(0,(folder/"output.log").stat().st_size-_LIMIT))
                return {"log":f.read(_LIMIT).decode(errors="replace")}
        _schedule(data["id"],action)
    result=[]
    for spec in sorted(_storage().glob("*/job.json")):
        entry=json.loads(spec.read_text(encoding="utf8"))
        if entry.get("root")==str(workspace):result.append(dict(entry,id=spec.parent.name))
    return {"items":result}

if __name__ == "__main__" and len(sys.argv)==3 and sys.argv[1]=="--job":
    raise SystemExit(_runner(sys.argv[2]))
